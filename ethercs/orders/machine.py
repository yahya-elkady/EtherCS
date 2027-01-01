"""
The only code that changes an order's status. Moves not listed here are refused, every move
is logged in order_events, and money states are set only by the payment interface.

Callers commit.
"""
from ethercs.models import Listing, Order, OrderEvent, db, naive_now
from ethercs.notifications import notify

AWAITING_PAYMENT = "AwaitingPayment"
FUNDED = "Funded"
SELLER_ACCEPTED = "SellerAccepted"
OFFER_SENT = "OfferSent"
IN_PROTECTION = "InProtection"
RELEASED = "Released"
REFUNDED = "Refunded"
EXPIRED = "Expired"
FROZEN = "Frozen"

FINAL = (RELEASED, REFUNDED, EXPIRED)
OPEN = (AWAITING_PAYMENT, FUNDED, SELLER_ACCEPTED, OFFER_SENT, IN_PROTECTION, FROZEN)
MONEY_STATES = (FUNDED, RELEASED, REFUNDED)
FREEZABLE = (FUNDED, SELLER_ACCEPTED, OFFER_SENT, IN_PROTECTION)

# (from, to) -> who may make the move
MOVES = {
    (AWAITING_PAYMENT, FUNDED): {"payment"},
    (AWAITING_PAYMENT, EXPIRED): {"system"},
    (FUNDED, SELLER_ACCEPTED): {"seller"},
    (SELLER_ACCEPTED, OFFER_SENT): {"steam"},
    (OFFER_SENT, IN_PROTECTION): {"steam"},
    (IN_PROTECTION, RELEASED): {"payment"},
    (FROZEN, RELEASED): {"payment"},
    **{(state, REFUNDED): {"payment"} for state in (*FREEZABLE, FROZEN)},
    **{(state, FROZEN): {"arbiter", "system"} for state in FREEZABLE},
}


# (status) -> what the buyer and the seller are told
MESSAGES = {
    FUNDED: ("Your payment is held for order #{}", "You sold an item! Accept and send it within 12 hours, order #{}"),
    OFFER_SENT: ("The trade offer is on its way. Check it and accept it on Steam, order #{}", None),
    IN_PROTECTION: ("Your item was delivered, order #{}", "Delivered. You are paid after protection, order #{}"),
    RELEASED: ("Order #{} is complete", "You have been paid for order #{}"),
    REFUNDED: ("You were refunded for order #{}", "Order #{} was refunded to the buyer"),
    EXPIRED: ("Order #{} expired unpaid", None),
    FROZEN: ("Order #{} is frozen while we look into it", "Order #{} is frozen while we look into it"),
}


class IllegalMove(Exception):
    pass


def log_event(order_id, from_status, to_status, actor, note=""):
    db.session.add(OrderEvent(order_id=order_id, from_status=from_status, to_status=to_status,
                              actor=actor, note=note[:255]))


def _listing_after(from_status, to_status):
    if to_status == EXPIRED:
        return "Active"
    if to_status in (IN_PROTECTION, RELEASED):
        return "Sold"
    if to_status == REFUNDED:
        # A declined offer goes back on sale. A seller who did not deliver, or reversed, is delisted.
        return "Active" if from_status == OFFER_SENT else "Removed"
    return None


def transition(order_id, from_status, to_status, actor, note="", **values):
    """Makes one move. False if the order is no longer in from_status (e.g. a repeated message)."""
    if actor not in MOVES.get((from_status, to_status), ()):
        raise IllegalMove(f"{actor} may not move an order from {from_status} to {to_status}")

    changed = (Order
               .query
               .filter_by(id=order_id, status=from_status)
               .update({"status": to_status, "updated_at": naive_now(), **values}))
    if changed != 1:
        return False

    log_event(order_id, from_status, to_status, actor, note)
    order = db.session.get(Order, order_id)
    told = zip((order.buyer_id, order.seller_id), MESSAGES.get(to_status, (None, None)), strict=True)
    for user_id, message in told:
        if message:
            notify(user_id, message.format(order_id), f"/orders/{order_id}")
    listing_status = _listing_after(from_status, to_status)
    if listing_status:
        listing_id = order.listing_id
        (Listing
         .query
         .filter(Listing.id == listing_id, Listing.status.in_(("Locked", "Sold")))
         .update({"status": listing_status}))
    return True
