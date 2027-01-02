"""
What happens to an order, and when. Web requests, the worker and the command line all come
through here, and each function commits its own work.
"""
import logging
from datetime import timedelta

from flask import current_app
from sqlalchemy.exc import IntegrityError

from ethercs.auth.queries import get_user_by_user_id
from ethercs.crypto import decrypt
from ethercs.escrow.payments import payments
from ethercs.listings.queries import get_listing_by_id
from ethercs.models import Listing, Order, Sale, db, naive_now
from ethercs.orders import limits
from ethercs.orders import machine as m
from ethercs.orders.offers import read_offer, read_trade
from ethercs.steam.client import fetch_inventory
from ethercs.steam.items import differs
from ethercs.support import cases, standing

PAYMENT_WINDOW = timedelta(minutes=15)
DELIVERY_WINDOW = timedelta(hours=12)  # from payment
TRADE_PROTECTION = timedelta(days=7)  # Steam's reversal window: the buyer cannot move the item
PROTECTION_PERIOD = timedelta(days=8)  # plus a day of margin before the seller is paid
UNVERIFIABLE_GRACE = timedelta(days=3)  # how long Steam may stay silent before a person decides
FREEZE_LIMIT = timedelta(days=30)
NEW_WALLET_DELAY = timedelta(hours=72)
PROBLEMS = {"not_received": "the item never arrived", "reverted": "the trade was reversed"}


def get_order(order_id):
    return db.session.get(Order, order_id, populate_existing=True)


def place_order(listing_id, buyer_id, amount=None, reference=None):
    """
    Reserves the listing and asks for payment. Returns ('ok'|'unpaid'|'unavailable', order id).
    `amount` is an agreed price other than the asking price. `reference` is a payment already
    held, for an auction's winning bid, the only way an auction listing is sold.
    """
    if reference is None:  # an auction's money was checked when it was bid
        price = amount if amount is not None else db.session.query(Listing.price).filter_by(id=listing_id).scalar()
        if price is not None and limits.refusal(price):
            return "unavailable", None

    # The conditional update lets only one of two simultaneous buyers succeed
    query = Listing.query.filter(Listing.id == listing_id, Listing.status == "Active", Listing.seller_id != buyer_id)
    if reference is None:
        query = query.filter(Listing.auction_ends_at.is_(None))
    if query.update({"status": "Locked"}) != 1:
        db.session.rollback()
        return "unavailable", None

    listing = get_listing_by_id(listing_id)
    listing.auction_ends_at = None  # if this sale fails it returns at a fixed price
    amount = listing.price if amount is None else amount
    order = Order(buyer_id=buyer_id, seller_id=listing.seller_id, listing_id=listing_id, amount=amount,
                  fee_bps=current_app.config["FEE_BPS"],
                  payment_reference=reference or payments.start(buyer_id, listing.seller_id, amount))
    db.session.add(order)
    db.session.flush()
    m.log_event(order.id, None, m.AWAITING_PAYMENT, "buyer")
    db.session.commit()

    order_id = order.id
    return ("ok" if check_payment(order_id) else "unpaid"), order_id


def abandon(order_id, reason):
    """Gives up on an order nobody has paid for, and relists the item."""
    if m.transition(order_id, m.AWAITING_PAYMENT, m.EXPIRED, "system", reason):
        db.session.commit()
    else:
        db.session.rollback()


def check_payment(order_id):
    """The payment interface's event: the money is held."""
    order = get_order(order_id)
    if order.status != m.AWAITING_PAYMENT or not payments.confirm(order.payment_reference):
        db.session.rollback()
        return False
    if not m.transition(order_id, m.AWAITING_PAYMENT, m.FUNDED, "payment", funded_at=naive_now()):
        db.session.rollback()
        return False
    db.session.commit()
    return True


def _settle(order_id, from_status, move, note):
    """Moves the money and the order together, or neither. `move` is 'release' or 'refund'."""
    order = get_order(order_id)
    to_status = m.RELEASED if move == "release" else m.REFUNDED
    if not getattr(payments, move)(order.payment_reference):
        db.session.rollback()
        logging.error("Order %s: payment %s failed", order_id, move)
        return False
    if not m.transition(order_id, from_status, to_status, "payment", note):
        db.session.rollback()
        return False
    if from_status == m.FROZEN:
        cases.close_for(order_id, move, note)
    if to_status == m.REFUNDED and from_status in (m.FUNDED, m.SELLER_ACCEPTED):
        db.session.flush()
        standing.on_undelivered(order.seller_id)
    if to_status == m.RELEASED:
        listing = get_listing_by_id(order.listing_id)
        db.session.add(Sale(order_id=order_id, asset_id=listing.asset_id, price=order.amount,
                            float_value=listing.float_value, paint_seed=listing.paint_seed))
    db.session.commit()
    return True


def follow_chain(order_id, from_status, move):
    """The contract already paid someone (an exit or the guardian), so the order follows it."""
    return _settle(order_id, from_status, move, f"Settled on chain ({move})")


def accept(order_id):
    """The seller agrees to deliver."""
    advance(order_id)  # a deadline that has passed applies first
    if not m.transition(order_id, m.FUNDED, m.SELLER_ACCEPTED, "seller"):
        db.session.rollback()
        return False
    db.session.commit()
    return True


def record_offer(order_id, offer_id):
    """
    Notes which offer the seller says they sent. It changes no state until Steam confirms it.
    """
    order = get_order(order_id)
    if order.status == m.SELLER_ACCEPTED and order.trade_offer_id == offer_id:
        return True
    try:
        changed = (Order
                   .query
                   .filter_by(id=order_id, status=m.SELLER_ACCEPTED, trade_offer_id=None)
                   .update({"trade_offer_id": offer_id}))
        if changed != 1:
            db.session.rollback()
            return False
        m.log_event(order_id, m.SELLER_ACCEPTED, m.SELLER_ACCEPTED, "seller", f"Offer {offer_id} reported")
        db.session.commit()
    except IntegrityError:  # the offer already belongs to another order
        db.session.rollback()
        return False
    return True


def _seller_key(order):
    seller = get_user_by_user_id(order.seller_id)
    return decrypt(seller.steam_api_key) if seller.steam_api_key else None


def _ask_steam(order):
    """(what Steam says about the order's offer, trade id). 'unknown' if it cannot be asked."""
    key = _seller_key(order)
    if not key or not order.trade_offer_id:
        return "unknown", None
    buyer = get_user_by_user_id(order.buyer_id)
    listing = get_listing_by_id(order.listing_id)
    return read_offer(key, order.trade_offer_id, buyer.steam_id, listing.assetid)


def _buyer_item_problem(order, buyer_steam_id):
    """
    Why the buyer's inventory contradicts the delivery, or None: the item differs from the one
    listed, or it was seen there and is gone while Steam still protects it. A private inventory,
    or an item never seen there, says nothing.
    """
    if not order.received_assetid or naive_now() - order.delivered_at >= TRADE_PROTECTION:
        return None
    inventory = fetch_inventory(str(buyer_steam_id))
    if inventory is None:
        return None
    assetid = str(order.received_assetid)
    if not any(str(a.get("assetid")) == assetid for a in inventory["assets"]):
        return "The item is no longer in the buyer's inventory" if order.item_seen_at else None

    listing = get_listing_by_id(order.listing_id)
    properties = next((p.get("asset_properties") for p in inventory.get("asset_properties") or []
                       if str(p.get("assetid")) == assetid), None)
    if differs(listing.float_value, listing.paint_seed, properties):
        return "The delivered item is not the copy that was listed"
    if not order.item_seen_at:
        order.item_seen_at = naive_now()
        db.session.commit()
    return None


def _check_delivered(order_id, sweep):
    """
    'confirmed' if the offer and the trade both still stand, 'reversed' (and refunded),
    'mismatch', 'missing' (the item is gone or different; frozen), or 'unknown'.
    """
    order = get_order(order_id)
    verdict, trade_id = _ask_steam(order)
    key = _seller_key(order)
    buyer_steam_id = get_user_by_user_id(order.buyer_id).steam_id

    trade_id = order.trade_id or trade_id
    trade, new_assetid = "unknown", None
    if key and trade_id:
        listing = get_listing_by_id(order.listing_id)
        trade, new_assetid = read_trade(key, trade_id, buyer_steam_id, listing.assetid)
        order.trade_id = trade_id
        if new_assetid:
            order.received_assetid = int(new_assetid)
        db.session.commit()

    if trade == "reversed" or verdict == "dead":
        seller_id, buyer_id = order.seller_id, order.buyer_id
        _settle(order_id, m.IN_PROTECTION, "refund", "Trade reversed")
        if sweep:
            _check_other_trades(order_id, seller_id, buyer_id)
        return "reversed"

    problem = _buyer_item_problem(get_order(order_id), buyer_steam_id)
    if problem:
        freeze(order_id, problem, "system")
        return "missing"

    if verdict == "mismatch":
        return "mismatch"
    return "confirmed" if verdict == "accepted" and trade == "complete" else "unknown"


def _check_other_trades(order_id, seller_id, buyer_id):
    """A reversal undoes all of an account's protected trades, so look at the others now."""
    others = (db.session
              .query(Order.id)
              .filter(Order.status == m.IN_PROTECTION, Order.id != order_id,
                      Order.seller_id.in_((seller_id, buyer_id)) | Order.buyer_id.in_((seller_id, buyer_id)))
              .all())
    for other in others:
        _check_delivered(other.id, sweep=False)


def check_steam(order_id):
    """Applies what Steam says to the order. Returns the verdict, or None if there is nothing to ask."""
    order = get_order(order_id)
    if order.status == m.IN_PROTECTION:
        return _check_delivered(order_id, sweep=True)
    if order.status not in (m.SELLER_ACCEPTED, m.OFFER_SENT) or not order.trade_offer_id:
        return None
    status, offer_id = order.status, order.trade_offer_id
    verdict, trade_id = _ask_steam(order)

    if status == m.SELLER_ACCEPTED:
        if verdict == "mismatch":
            # Clear it so the seller can report the right one
            Order.query.filter_by(id=order_id, status=status).update({"trade_offer_id": None})
            m.log_event(order_id, status, status, "steam", f"Offer {offer_id} does not match this sale")
            db.session.commit()
        elif verdict in ("sent", "accepted", "dead") and m.transition(order_id, status, m.OFFER_SENT, "steam"):
            db.session.commit()
            status = m.OFFER_SENT

    if status == m.OFFER_SENT:
        if verdict == "accepted" and m.transition(order_id, status, m.IN_PROTECTION, "steam",
                                                  delivered_at=naive_now(), trade_id=trade_id):
            db.session.commit()
            _check_delivered(order_id, sweep=True)  # the offer may already have been reversed
        elif verdict == "dead":
            _settle(order_id, status, "refund", "Trade offer declined, cancelled or expired")

    return verdict


def report_problem(order_id, reason):
    """
    The buyer disagrees that the item arrived and stayed. That never moves money by itself:
    Steam is asked again, and if it still says delivered, a person decides.
    """
    if check_steam(order_id) == "reversed":
        return True
    order = get_order(order_id)
    if order.status == m.FROZEN:
        return True
    return order.status == m.IN_PROTECTION and freeze(order_id, f"Buyer reports: {PROBLEMS[reason]}", "system")


def freeze(order_id, reason, actor="arbiter"):
    order = get_order(order_id)
    if order.status not in m.FREEZABLE:
        return False
    if not m.transition(order_id, order.status, m.FROZEN, actor, reason, frozen_at=naive_now()):
        db.session.rollback()
        return False
    if actor == "system":  # someone has to look; staff and the command line record their own reason
        cases.open_case(order_id, reason)
    db.session.commit()
    return True


def resolve(order_id, move, reason):
    """The arbiter's decision on a frozen order."""
    return _settle(order_id, m.FROZEN, move, reason)


def advance(order_id, at=None):
    """Applies whatever the clock and Steam say is due. Safe to call at any time, any number of times."""
    at = at or naive_now()
    order = get_order(order_id)

    if order.status == m.AWAITING_PAYMENT:
        if check_payment(order_id):
            return
        order = get_order(order_id)
        if at - order.created_at >= PAYMENT_WINDOW:
            if m.transition(order_id, m.AWAITING_PAYMENT, m.EXPIRED, "system", "Not paid in time"):
                db.session.commit()

    elif order.status == m.FUNDED:
        if at - order.funded_at >= DELIVERY_WINDOW:
            _settle(order_id, m.FUNDED, "refund", "Seller did not accept in time")

    elif order.status == m.SELLER_ACCEPTED:
        verdict = check_steam(order_id)
        order = get_order(order_id)
        overdue = at - order.funded_at - DELIVERY_WINDOW
        if order.status != m.SELLER_ACCEPTED or overdue < timedelta(0):
            return
        if order.trade_offer_id and verdict == "unknown":
            # It may have been delivered: never refund blind
            if overdue >= UNVERIFIABLE_GRACE:
                freeze(order_id, "Steam could not confirm the reported offer", "system")
        else:
            _settle(order_id, m.SELLER_ACCEPTED, "refund", "Offer not sent in time")

    elif order.status == m.OFFER_SENT:
        check_steam(order_id)

    elif order.status == m.IN_PROTECTION:
        verdict = check_steam(order_id)  # refunds a reversal at once
        order = get_order(order_id)
        if order.status != m.IN_PROTECTION:
            return
        overdue = at - order.delivered_at - PROTECTION_PERIOD
        if overdue < timedelta(0):
            return
        if verdict == "confirmed":
            seller = get_user_by_user_id(order.seller_id)
            if seller.wallet_changed_at and at - seller.wallet_changed_at < NEW_WALLET_DELAY:
                return  # gives a hijacked account's owner time to notice before money goes to a new wallet
            _settle(order_id, m.IN_PROTECTION, "release", "Protection period passed")
        elif verdict == "mismatch" or overdue >= UNVERIFIABLE_GRACE:
            freeze(order_id, "Delivery could not be confirmed again", "system")

    elif order.status == m.FROZEN:
        if at - order.frozen_at >= FREEZE_LIMIT:
            move = "release" if order.delivered_at else "refund"
            resolve(order_id, move, "No decision within 30 days")
