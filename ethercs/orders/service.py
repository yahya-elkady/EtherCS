"""
What happens to an order, and when. Web requests, the worker and the command line all come
through here, and each function commits its own work.
"""
import logging
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from ethercs.auth.queries import get_user_by_user_id
from ethercs.crypto import decrypt
from ethercs.escrow.payments import payments
from ethercs.listings.queries import get_listing_by_id
from ethercs.models import Listing, Order, db, naive_now
from ethercs.orders import machine as m
from ethercs.orders.offers import read_offer

PAYMENT_WINDOW = timedelta(minutes=15)
DELIVERY_WINDOW = timedelta(hours=12)  # from payment
PROTECTION_PERIOD = timedelta(days=8)  # Steam's 7 days plus a day of margin
UNVERIFIABLE_GRACE = timedelta(days=3)  # how long Steam may stay silent before a person decides
FREEZE_LIMIT = timedelta(days=30)


def get_order(order_id):
    return db.session.get(Order, order_id, populate_existing=True)


def place_order(listing_id, buyer_id):
    """Reserves the listing and asks for payment. Returns ('ok'|'unpaid'|'unavailable', order id)."""
    # The conditional update lets only one of two simultaneous buyers succeed
    locked = (Listing
              .query
              .filter(Listing.id == listing_id, Listing.status == "Active", Listing.seller_id != buyer_id)
              .update({"status": "Locked"}))
    if locked != 1:
        db.session.rollback()
        return "unavailable", None

    listing = get_listing_by_id(listing_id)
    order = Order(buyer_id=buyer_id, seller_id=listing.seller_id, listing_id=listing_id, amount=listing.price,
                  payment_reference=payments.start(buyer_id, listing.seller_id, listing.price))
    db.session.add(order)
    db.session.flush()
    m.log_event(order.id, None, m.AWAITING_PAYMENT, "buyer")
    db.session.commit()

    order_id = order.id
    return ("ok" if check_payment(order_id) else "unpaid"), order_id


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
    db.session.commit()
    return True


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


def _ask_steam(order):
    """What Steam says about the order's offer. 'unknown' if it cannot be asked."""
    seller = get_user_by_user_id(order.seller_id)
    if not seller.steam_api_key or not order.trade_offer_id:
        return "unknown"
    buyer = get_user_by_user_id(order.buyer_id)
    listing = get_listing_by_id(order.listing_id)
    return read_offer(decrypt(seller.steam_api_key), order.trade_offer_id, buyer.steam_id, listing.assetid)


def check_steam(order_id):
    """Applies what Steam says to the order. Returns the verdict, or None if there is nothing to ask."""
    order = get_order(order_id)
    if order.status not in (m.SELLER_ACCEPTED, m.OFFER_SENT, m.IN_PROTECTION) or not order.trade_offer_id:
        return None
    status, offer_id = order.status, order.trade_offer_id
    verdict = _ask_steam(order)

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
                                                  delivered_at=naive_now()):
            db.session.commit()
        elif verdict == "dead":
            _settle(order_id, status, "refund", "Trade offer declined, cancelled or expired")
    elif status == m.IN_PROTECTION and verdict == "dead":
        _settle(order_id, status, "refund", "Trade reversed")

    return verdict


def freeze(order_id, reason, actor="arbiter"):
    order = get_order(order_id)
    if order.status not in m.FREEZABLE:
        return False
    if not m.transition(order_id, order.status, m.FROZEN, actor, reason, frozen_at=naive_now()):
        db.session.rollback()
        return False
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
        overdue = at - order.delivered_at - PROTECTION_PERIOD
        if order.status != m.IN_PROTECTION or overdue < timedelta(0):
            return
        if verdict == "accepted":
            _settle(order_id, m.IN_PROTECTION, "release", "Protection period passed")
        elif verdict == "mismatch" or overdue >= UNVERIFIABLE_GRACE:
            freeze(order_id, "Delivery could not be confirmed again", "system")

    elif order.status == m.FROZEN:
        if at - order.frozen_at >= FREEZE_LIMIT:
            move = "release" if order.delivered_at else "refund"
            resolve(order_id, move, "No decision within 30 days")
