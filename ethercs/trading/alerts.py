"""What happens when something goes on sale: watch alerts, saved searches and buy orders."""
from urllib.parse import parse_qs

from werkzeug.datastructures import MultiDict

from ethercs.escrow.payments import payments
from ethercs.listings import search
from ethercs.models import BuyOrder, Listing, SavedSearch, User, Watch, db
from ethercs.notifications import notify
from ethercs.orders import service


def on_listed(listing_id):
    """Call after a listing is created or its price changes."""
    listing = db.session.get(Listing, listing_id)
    if not listing or listing.status != "Active" or listing.auction_ends_at:
        return
    link = f"/listing/{listing.id}"
    told = set()
    for watch in Watch.query.filter(Watch.asset_id == listing.asset_id, Watch.user_id != listing.seller_id):
        if watch.max_price is None or listing.price <= watch.max_price:
            notify(watch.user_id, f"{listing.asset.name} is listed at ${listing.price}", link)
            told.add(watch.user_id)
    for saved in SavedSearch.query.filter(SavedSearch.user_id != listing.seller_id):
        if saved.user_id not in told and matches(saved.query_string, listing.id):
            notify(saved.user_id, f"A new match for “{saved.name}”: ${listing.price}", link)
            told.add(saved.user_id)
    db.session.commit()
    fill_buy_orders(listing_id)


def matches(query_string, listing_id):
    args = MultiDict((name, value) for name, values in parse_qs(query_string).items() for value in values)
    return search.filtered(args).filter(Listing.id == listing_id).first() is not None


def fill_buy_orders(listing_id):
    """Buys the listing for the highest buy order that fits it, oldest first among equals."""
    listing = db.session.get(Listing, listing_id)
    if payments.on_chain() or not payments.available() or listing.status != "Active":
        return None

    query = (BuyOrder.query.join(User, User.id == BuyOrder.user_id)
             .filter(BuyOrder.status == "active", BuyOrder.asset_id == listing.asset_id,
                     BuyOrder.max_price >= listing.price, BuyOrder.user_id != listing.seller_id,
                     User.trade_link.isnot(None))
             .order_by(BuyOrder.max_price.desc(), BuyOrder.id))
    value = listing.float_value
    wanted = [o for o in query
              if (o.float_min is None or (value is not None and value >= o.float_min))
              and (o.float_max is None or (value is not None and value <= o.float_max))]

    for buy_order in wanted:
        buy_order_id, buyer_id = buy_order.id, buy_order.user_id
        result, order_id = service.place_order(listing_id, buyer_id)
        if result == "unavailable":
            return None
        buy_order = db.session.get(BuyOrder, buy_order_id)
        if result == "ok":
            buy_order.status = "filled"
            notify(buyer_id, "Your buy order was filled", f"/orders/{order_id}")
            db.session.commit()
            return order_id
        # The money was not locked up when the order was placed, and is not there now
        service.abandon(order_id, "The buy order could not be paid")
        buy_order = db.session.get(BuyOrder, buy_order_id)
        buy_order.status = "paused"
        notify(buyer_id, "A buy order was paused because it could not be paid", "/trading")
        db.session.commit()
    return None
