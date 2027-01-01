"""Reading orders."""
from ethercs.crypto import decrypt
from ethercs.models import Asset, Listing, Order, User, db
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
