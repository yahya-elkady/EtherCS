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
    row = (db.session
           .query(Listing.assetid, User.steam_id, User.trade_link)
           .join(Order, Order.listing_id == Listing.id)
           .join(User, User.id == Order.buyer_id)
           .filter(Order.id == order_id)
           .first())
    if not row or not row.trade_link:
        return None

    partner_id, trade_token = parse_trade_link(decrypt(row.trade_link))
    return {
        "item_assetid": str(row.assetid),
        "buyer_steam_id": str(row.steam_id),
        "buyer_partner_id": str(partner_id),
        "buyer_trade_token": trade_token,
        "message": f"EtherCS - Order #{order_id}",
    }
