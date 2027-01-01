"""Reading orders."""
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal
from statistics import median

from ethercs.crypto import decrypt
from ethercs.models import Asset, Listing, Order, OrderEvent, User, db
from ethercs.orders import machine as m
from ethercs.steam.inventory import parse_trade_link

AWAITING_OFFER_RESULT = (m.SELLER_ACCEPTED, m.OFFER_SENT, m.IN_PROTECTION)

STATUS_LABELS = {
    m.AWAITING_PAYMENT: "Waiting for payment",
    m.FUNDED: "Paid, waiting for the seller",
    m.SELLER_ACCEPTED: "Seller accepted",
    m.OFFER_SENT: "Trade offer sent",
    m.IN_PROTECTION: "Delivered, in Steam's protection period",
    m.RELEASED: "Complete",
    m.REFUNDED: "Refunded to the buyer",
    m.EXPIRED: "Expired, never paid",
    m.FROZEN: "Frozen while we look into it",
}


def _orders_with_other_party(mine, theirs, user_id):
    rows = (db.session
            .query(Order, Listing.icon_url, Listing.inspect_link, Asset.name, User.display_name, User.profile_url)
            .join(Listing, Order.listing_id == Listing.id)
            .join(Asset, Listing.asset_id == Asset.id)
            .join(User, theirs == User.id)
            .filter(mine == user_id)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .all())
    return [
        {
            "order_id": order.id,
            "amount": order.amount,
            "status": order.status,
            "status_label": STATUS_LABELS[order.status],
            "created_at": order.created_at,
            "trade_offer_id": order.trade_offer_id,
            "icon_url": icon_url,
            "inspect_link": inspect_link,
            "market_name": market_name,
            "other_name": name,
            "other_profile": profile_url,
        }
        for order, icon_url, inspect_link, market_name, name, profile_url in rows
    ]


def order_view(order, selling):
    """One order as the pages show it."""
    mine, theirs = (Order.seller_id, Order.buyer_id) if selling else (Order.buyer_id, Order.seller_id)
    user_id = order.seller_id if selling else order.buyer_id
    return next(o for o in _orders_with_other_party(mine, theirs, user_id) if o["order_id"] == order.id)


def get_sales_by_user_id(user_id):
    return _orders_with_other_party(Order.seller_id, Order.buyer_id, user_id)


def get_purchases_by_user_id(user_id):
    return _orders_with_other_party(Order.buyer_id, Order.seller_id, user_id)


def get_pending_trades_by_user(user_id):
    orders = (Order.query
              .filter(Order.seller_id == user_id, Order.status.in_(AWAITING_OFFER_RESULT),
                      Order.trade_offer_id.isnot(None))
              .all())
    return [{"offer_id": order.trade_offer_id} for order in orders]


def get_order_by_offer_id(offer_id, seller_id):
    return (Order.query
            .filter(Order.trade_offer_id == offer_id, Order.seller_id == seller_id,
                    Order.status.in_(AWAITING_OFFER_RESULT))
            .first())


def build_trade_payload(order_id):
    """Everything a seller needs to send the offer, by hand or with the extension."""
    row = (db.session
           .query(Order.amount, Order.seller_id, Listing.assetid, Listing.icon_url, Asset.name,
                  User.steam_id, User.trade_link, User.display_name)
           .join(Listing, Order.listing_id == Listing.id)
           .join(Asset, Listing.asset_id == Asset.id)
           .join(User, User.id == Order.buyer_id)
           .filter(Order.id == order_id)
           .first())
    if not row or not row.trade_link:
        return None

    trade_url = decrypt(row.trade_link)
    partner_id, trade_token = parse_trade_link(trade_url)
    return {
        "order_id": order_id,
        "price": str(row.amount),
        "item_name": row.name,
        "icon_url": row.icon_url,
        "item_assetid": str(row.assetid),
        "buyer_name": row.display_name,
        "buyer_steam_id": str(row.steam_id),
        "buyer_partner_id": str(partner_id),
        "buyer_trade_token": trade_token,
        "trade_url": trade_url,
        "seller_steam_id": str(db.session.get(User, row.seller_id).steam_id),
        "message": f"EtherCS - Order #{order_id}",
    }


def _open_orders(mine, user_id):
    return (db.session
            .query(Order, Asset.name, Listing.assetid, User.steam_id)
            .join(Listing, Order.listing_id == Listing.id)
            .join(Asset, Listing.asset_id == Asset.id)
            .join(User, User.id == Order.seller_id)
            .filter(mine == user_id, Order.status.in_(m.OPEN))
            .order_by(Order.id.desc())
            .all())


def extension_status(user_id):
    """What the extension popup shows, and what a buyer needs to check an incoming offer."""
    def view(order, name, assetid, seller_steam_id):
        return {"order_id": order.id, "item_name": name, "status": order.status,
                "status_label": STATUS_LABELS[order.status],
                "offer_id": str(order.trade_offer_id) if order.trade_offer_id else None,
                "item_assetid": str(assetid), "seller_steam_id": str(seller_steam_id)}

    return {"sales": [view(*row) for row in _open_orders(Order.seller_id, user_id)],
            "purchases": [view(*row) for row in _open_orders(Order.buyer_id, user_id)]}


def seller_gets(price, fee_bps):
    """What reaches the seller. The fee is rounded down, in the seller's favour."""
    fee = (Decimal(price) * fee_bps / 10_000).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return Decimal(price) - fee


def seller_record(user_id):
    """How a seller has done so far, for buyers to judge."""
    delivered = (Order.query
                 .filter(Order.seller_id == user_id, Order.status.in_((m.IN_PROTECTION, m.RELEASED)))
                 .all())
    # Refunds that were the seller's doing: never sent, or reversed
    failed = (db.session.query(OrderEvent.from_status)
              .join(Order, Order.id == OrderEvent.order_id)
              .filter(Order.seller_id == user_id, OrderEvent.to_status == m.REFUNDED,
                      OrderEvent.from_status.in_((m.FUNDED, m.SELLER_ACCEPTED, m.IN_PROTECTION)))
              .all())
    reversals = sum(1 for (from_status,) in failed if from_status == m.IN_PROTECTION)
    completed = sum(1 for o in delivered if o.status == m.RELEASED)
    hours = [(o.delivered_at - o.funded_at).total_seconds() / 3600
             for o in delivered if o.delivered_at and o.funded_at]
    attempts = len(delivered) + len(failed)
    return {
        "completed": completed,
        "delivery_rate": round(100 * len(delivered) / attempts) if attempts else None,
        "typical_hours": round(median(hours), 1) if hours else None,
        "reversals": reversals,
        "failed": len(failed),
    }


def escrow_totals():
    """The public proof: money held should equal what open paid orders are owed."""
    from ethercs.models import Bid, SimulatedPayment

    def total(column, *where):
        return Decimal(db.session.query(db.func.coalesce(db.func.sum(column), 0)).filter(*where).scalar())

    paid_open = (m.FUNDED, m.SELLER_ACCEPTED, m.OFFER_SENT, m.IN_PROTECTION, m.FROZEN)
    held = total(SimulatedPayment.amount, SimulatedPayment.state == "held")
    owed = total(Order.amount, Order.status.in_(paid_open)) + total(Bid.amount, Bid.state == "leading")
    return {"held": held, "owed": owed, "matches": held == owed,
            "open_orders": Order.query.filter(Order.status.in_(paid_open)).count(),
            "completed": Order.query.filter_by(status=m.RELEASED).count()}


def timeline(order):
    """The order's path as a list of steps for its page."""
    reached = {}
    for event in OrderEvent.query.filter_by(order_id=order.id).order_by(OrderEvent.id):
        reached.setdefault(event.to_status, event)
    path = [(m.AWAITING_PAYMENT, "Order placed"), (m.FUNDED, "Money held"), (m.SELLER_ACCEPTED, "Seller accepted"),
            (m.OFFER_SENT, "Trade offer sent"), (m.IN_PROTECTION, "Item delivered"), (m.RELEASED, "Seller paid")]
    ends = {m.REFUNDED: "Buyer refunded", m.EXPIRED: "Expired unpaid", m.FROZEN: "Frozen for review"}

    steps = []
    stopped = order.status in ends
    for status, label in path:
        event = reached.get(status)
        if stopped and not event:
            continue
        steps.append({"label": label, "at": event.created_at if event else None,
                      "state": "current" if status == order.status else "done" if event else "todo"})
    if stopped:
        event = reached.get(order.status)
        steps.append({"label": ends[order.status], "at": event.created_at if event else None,
                      "state": "problem", "note": event.note if event else ""})
    return steps


def next_deadline(order):
    """(when, what happens then), or None."""
    from ethercs.orders import service
    if order.status == m.AWAITING_PAYMENT:
        return order.created_at + service.PAYMENT_WINDOW, "The order expires if it is not paid"
    if order.status in (m.FUNDED, m.SELLER_ACCEPTED):
        return order.funded_at + service.DELIVERY_WINDOW, "The buyer is refunded if no offer is sent"
    if order.status == m.IN_PROTECTION:
        return order.delivered_at + service.PROTECTION_PERIOD, "The seller is paid if the trade still stands"
    if order.status == m.FROZEN:
        return (order.frozen_at + timedelta(days=service.FREEZE_LIMIT.days),
                "Without a decision the default applies")
    return None
