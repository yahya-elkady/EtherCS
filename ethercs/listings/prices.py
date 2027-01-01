"""Reading a price a user typed, and suggesting one from what similar items sold for."""
from decimal import Decimal, InvalidOperation
from statistics import median

from sqlalchemy import func

from ethercs.models import Listing, Sale, db

MAX_PRICE = Decimal("99999999.99")


def parse_price(raw):
    """A price in whole cents within range, or None."""
    try:
        price = Decimal(raw)
    except (InvalidOperation, TypeError):
        return None
    if not price.is_finite() or not Decimal("0.01") <= price <= MAX_PRICE:
        return None
    if price != price.quantize(Decimal("0.01")):
        return None
    return price


def suggested_price(asset_id):
    """(price, what it is based on), or (None, None) with nothing to go on."""
    recent = [row.price for row in (db.session.query(Sale.price)
                                    .filter(Sale.asset_id == asset_id)
                                    .order_by(Sale.sold_at.desc(), Sale.id.desc())
                                    .limit(20))]
    if recent:
        return median(recent).quantize(Decimal("0.01")), f"median of the last {len(recent)} sales here"
    lowest = db.session.query(func.min(Listing.price)).filter_by(asset_id=asset_id, status="Active").scalar()
    if lowest is not None:
        return Decimal(lowest).quantize(Decimal("0.01")), "cheapest listing here"
    return None, None
