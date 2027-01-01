"""
Auctions. A bid's money is held from the moment it is placed and returned the moment it is
outbid. The winning bid becomes an ordinary order that is already paid for.
"""
from datetime import timedelta
from decimal import ROUND_UP, Decimal

from flask import current_app

from ethercs.escrow.payments import payments
from ethercs.models import Bid, Listing, db, naive_now
from ethercs.notifications import notify
from ethercs.orders import limits, service

MIN_HOURS, MAX_HOURS = 1, 168
ANTI_SNIPE = timedelta(minutes=5)  # a late bid pushes the end back this far
STEP = Decimal("0.05")


def leader(listing_id):
    return Bid.query.filter_by(listing_id=listing_id, state="leading").first()


def minimum_bid(listing):
    top = leader(listing.id)
    if not top:
        return listing.price
    return top.amount + max(Decimal("0.01"), (top.amount * STEP).quantize(Decimal("0.01"), rounding=ROUND_UP))


def start(listing_id, seller_id, hours):
    listing = db.session.get(Listing, listing_id)
    if payments.on_chain() or not MIN_HOURS <= hours <= MAX_HOURS:
        return False
    if not listing or listing.seller_id != seller_id or listing.status != "Active" or listing.auction_ends_at:
        return False
    listing.auction_ends_at = naive_now() + timedelta(hours=hours)
    db.session.commit()
    return True


def bid(listing_id, bidder_id, amount):
    """None, or why the bid was refused."""
    if not payments.available():
        return "Bidding is not available yet"
    # One bid at a time on a listing
    listing = Listing.query.filter_by(id=listing_id).with_for_update().first()
    now = naive_now()
    if not listing or listing.status != "Active" or not listing.auction_ends_at or listing.auction_ends_at <= now:
        db.session.rollback()
        return "This auction is over"
    if listing.seller_id == bidder_id:
        db.session.rollback()
        return "You cannot bid on your own item"
    least = minimum_bid(listing)
    if amount < least:
        db.session.rollback()
        return f"Bid at least ${least}"

    previous = leader(listing_id)
    too_much = limits.refusal(amount - (previous.amount if previous else 0))
    if too_much or (current_app.config["ORDER_LIMIT"] and amount > current_app.config["ORDER_LIMIT"]):
        db.session.rollback()
        return too_much or f"For now, one order can be at most ${current_app.config['ORDER_LIMIT']}"

    reference = payments.start(bidder_id, listing.seller_id, amount)
    if not payments.confirm(reference) or (previous and not payments.refund(previous.payment_reference)):
        db.session.rollback()
        return "The payment did not go through"
    if previous:
        previous.state = "refunded"
        if previous.bidder_id != bidder_id:
            notify(previous.bidder_id, "You were outbid. Your money was returned", f"/listing/{listing_id}")
    db.session.add(Bid(listing_id=listing_id, bidder_id=bidder_id, amount=amount, payment_reference=reference))
    if listing.auction_ends_at - now < ANTI_SNIPE:
        listing.auction_ends_at = now + ANTI_SNIPE
    notify(listing.seller_id, f"New bid of ${amount} on your auction", f"/listing/{listing_id}")
    db.session.commit()
    return None


def settle(at=None):
    """Closes every auction whose time is up."""
    at = at or naive_now()
    ended = [row.id for row in db.session.query(Listing.id)
             .filter(Listing.status == "Active", Listing.auction_ends_at <= at)]
    for listing_id in ended:
        top = leader(listing_id)
        if not top:
            db.session.get(Listing, listing_id).auction_ends_at = None  # back to a fixed price
            db.session.commit()
            continue
        bid_id, bidder_id = top.id, top.bidder_id
        result, order_id = service.place_order(listing_id, bidder_id, amount=top.amount,
                                               reference=top.payment_reference)
        if result == "ok":
            db.session.get(Bid, bid_id).state = "won"
            notify(bidder_id, "You won the auction", f"/orders/{order_id}")
            db.session.commit()
