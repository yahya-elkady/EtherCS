"""
Price offers. The buyer's money stays with them until the seller accepts; then it goes into
escrow through the same order states as any other sale.
"""
from datetime import timedelta

from ethercs.escrow.payments import payments
from ethercs.models import Bargain, Listing, db, naive_now
from ethercs.notifications import notify
from ethercs.orders import service

OFFER_LIFETIME = timedelta(hours=24)


def make(listing_id, buyer_id, amount):
    """None, or why the offer was refused."""
    if payments.on_chain():
        return "Offers are not available with on-chain payments yet"
    listing = db.session.get(Listing, listing_id)
    if not listing or listing.status != "Active" or listing.auction_ends_at or listing.seller_id == buyer_id:
        return "That listing does not take offers"
    if not amount < listing.price:
        return "Offer less than the asking price, or just buy it"
    for old in Bargain.query.filter_by(listing_id=listing_id, buyer_id=buyer_id, status="open"):
        old.status = "withdrawn"
    db.session.add(Bargain(listing_id=listing_id, buyer_id=buyer_id, amount=amount,
                           expires_at=naive_now() + OFFER_LIFETIME))
    notify(listing.seller_id, f"New offer of ${amount} for your listing", "/trading")
    db.session.commit()
    return None


def close(bargain, user_id, action):
    """'withdraw' by the buyer, 'decline' by the seller. False if not theirs or not open."""
    seller_id = db.session.get(Listing, bargain.listing_id).seller_id
    allowed = {"withdraw": bargain.buyer_id, "decline": seller_id}
    if bargain.status != "open" or allowed.get(action) != user_id:
        return False
    bargain.status = "withdrawn" if action == "withdraw" else "declined"
    if action == "decline":
        notify(bargain.buyer_id, f"Your offer of ${bargain.amount} was declined", "/trading")
    db.session.commit()
    return True


def accept(bargain, seller_id):
    """None, or why it could not be accepted."""
    listing = db.session.get(Listing, bargain.listing_id)
    if listing.seller_id != seller_id or bargain.status != "open" or bargain.expires_at <= naive_now():
        return "That offer can no longer be accepted"
    if not payments.available():
        return "Purchases are not available yet"
    bargain_id, buyer_id, amount, listing_id = bargain.id, bargain.buyer_id, bargain.amount, bargain.listing_id

    result, order_id = service.place_order(listing_id, buyer_id, amount=amount)
    if result == "unavailable":
        return "The item is no longer available"
    bargain = db.session.get(Bargain, bargain_id)
    if result == "unpaid":
        service.abandon(order_id, "The buyer could not pay an accepted offer")
        bargain.status = "expired"
        db.session.commit()
        return "The buyer could not pay, so the item stays listed"

    bargain.status = "accepted"
    for other in Bargain.query.filter_by(listing_id=listing_id, status="open"):
        other.status = "declined"
    notify(buyer_id, f"Your offer of ${amount} was accepted", f"/orders/{order_id}")
    db.session.commit()
    return None


def expire():
    Bargain.query.filter(Bargain.status == "open", Bargain.expires_at <= naive_now()).update({"status": "expired"})
    db.session.commit()
