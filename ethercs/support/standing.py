"""
What happens to a seller who does not deliver: a warning, then limits, then a ban.
A strike is a paid order the seller never accepted or never sent, in the last 90 days.
Reversals are not counted here: either side can cause one.
"""
from datetime import timedelta

from ethercs.models import Listing, Order, OrderEvent, User, db, naive_now
from ethercs.notifications import notify
from ethercs.orders import machine as m

STRIKE_LIFETIME = timedelta(days=90)
WARN, LIMIT, BAN = 1, 2, 3
LIMITED_LISTINGS = 3


def strikes(user_id):
    user = db.session.get(User, user_id)
    since = naive_now() - STRIKE_LIFETIME
    if user.strikes_cleared_at:
        since = max(since, user.strikes_cleared_at)
    return (db.session.query(OrderEvent.id)
            .join(Order, Order.id == OrderEvent.order_id)
            .filter(Order.seller_id == user_id, OrderEvent.to_status == m.REFUNDED,
                    OrderEvent.from_status.in_((m.FUNDED, m.SELLER_ACCEPTED)), OrderEvent.created_at > since)
            .count())


def selling_problem(user_id, adding=1):
    """Why this user may not put more items up for sale, or None."""
    user = db.session.get(User, user_id)
    count = strikes(user_id)
    if user.banned or count >= BAN:
        return "Selling is closed on your account. Contact support if you think this is wrong"
    if count >= LIMIT:
        active = Listing.query.filter(Listing.seller_id == user_id, Listing.status.in_(("Active", "Locked"))).count()
        if active + adding > LIMITED_LISTINGS:
            return f"After {count} undelivered sales you can have {LIMITED_LISTINGS} listings at a time"
    return None


def on_undelivered(seller_id):
    """Call after a strike. Does not commit."""
    count = strikes(seller_id)
    if count >= BAN:
        Listing.query.filter_by(seller_id=seller_id, status="Active").update({"status": "Removed"})
        notify(seller_id, "Selling is closed on your account after repeated undelivered sales", "/settings")
    elif count >= LIMIT:
        notify(seller_id, f"Your account is limited to {LIMITED_LISTINGS} listings after undelivered sales")
    elif count >= WARN:
        notify(seller_id, "Warning: a paid order was refunded because you did not deliver")
