"""Finding listings: market search and filters, price history, similar items."""
from decimal import Decimal, InvalidOperation

from sqlalchemy import String, cast, func
from sqlalchemy.orm import contains_eager

from ethercs.models import Asset, Listing, Sale, db

PAGE_SIZE = 24
WEARS = (("FN", "Factory New"), ("MW", "Minimal Wear"), ("FT", "Field-Tested"), ("WW", "Well-Worn"),
         ("BS", "Battle-Scarred"))
SORTS = {
    "price_asc": ("Price: low to high", (Listing.price.asc(),)),
    "price_desc": ("Price: high to low", (Listing.price.desc(),)),
    "float_asc": ("Float: low to high", (Listing.float_value.is_(None), Listing.float_value.asc())),
    "float_desc": ("Float: high to low", (Listing.float_value.desc(),)),
    "newest": ("Newest", (Listing.created_at.desc(),)),
}


def _number(text, kind=float):
    try:
        value = kind((text or "").strip().replace(",", "."))
    except (ValueError, InvalidOperation):
        return None
    return value if value == value and abs(value) < 10**9 else None  # no NaN or infinity


def _contains(column, text):
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


def active_listings():
    return (Listing.query
            .join(Asset, Listing.asset_id == Asset.id)
            .options(contains_eager(Listing.asset))
            .filter(Listing.status == "Active"))


def filtered(args):
    """The active listings that match the filters in a query string."""
    query = active_listings()
    for word in (args.get("q") or "").split()[:8]:
        query = query.filter(_contains(Asset.name, word))

    for name, column in (("weapon", Asset.weapon_type), ("rarity", Asset.quality)):
        if args.get(name):
            query = query.filter(column == args[name])

    wears = [w for w in args.getlist("wear") if w in dict(WEARS)]
    if wears:
        query = query.filter(Listing.wear.in_(wears))

    for name, column, kind in (("float", Listing.float_value, float), ("price", Listing.price, Decimal)):
        low, high = _number(args.get(f"{name}_min"), kind), _number(args.get(f"{name}_max"), kind)
        if low is not None:
            query = query.filter(column >= low)
        if high is not None:
            query = query.filter(column <= high)

    seed = _number(args.get("seed"), int)
    if seed is not None:
        query = query.filter(Listing.paint_seed == seed)
    if args.get("sticker"):
        query = query.filter(_contains(cast(Listing.stickers, String(2000)), args["sticker"].strip()[:60]))
    for flag, column in (("stattrak", Listing.stattrak), ("souvenir", Listing.souvenir)):
        if args.get(flag) == "1":
            query = query.filter(column.is_(True))

    if args.get("sale") == "auction":
        query = query.filter(Listing.auction_ends_at.isnot(None))
    elif args.get("sale") == "buy":
        query = query.filter(Listing.auction_ends_at.is_(None))
    return query


def search(args):
    """(listings on this page, total, page, pages)."""
    query = filtered(args)
    total = query.order_by(None).count()
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(max(_number(args.get("page"), int) or 1, 1), pages)
    order = SORTS.get(args.get("sort"), SORTS["price_asc"])[1]
    listings = query.order_by(*order, Listing.id).limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE).all()
    return listings, total, page, pages


def filter_choices():
    """The weapon types and rarities that have something on sale."""
    def values(column):
        rows = (db.session.query(column)
                .join(Listing, Listing.asset_id == Asset.id)
                .filter(Listing.status == "Active", column.isnot(None))
                .distinct())
        return sorted(row[0] for row in rows)

    return {"weapons": values(Asset.weapon_type), "rarities": values(Asset.quality)}


def similar_listings(listing, limit=4):
    """Other copies of the same item first, then the same weapon near the price."""
    same = (active_listings()
            .filter(Listing.asset_id == listing.asset_id, Listing.id != listing.id)
            .order_by(Listing.price)
            .limit(limit).all())
    if len(same) < limit and listing.asset.weapon_type:
        same += (active_listings()
                 .filter(Listing.asset_id != listing.asset_id, Asset.weapon_type == listing.asset.weapon_type)
                 .order_by(func.abs(Listing.price - listing.price))
                 .limit(limit - len(same)).all())
    return same


def recent_sales(asset_id, limit=30):
    return (Sale.query.filter_by(asset_id=asset_id)
            .order_by(Sale.sold_at.desc(), Sale.id.desc())
            .limit(limit).all())


def chart(sales, width=600, height=160, pad=8):
    """SVG polyline points for sale prices, oldest first. None with fewer than two sales."""
    if len(sales) < 2:
        return None
    prices = [float(s.price) for s in reversed(sales)]
    low, high = min(prices), max(prices)
    span = (high - low) or 1
    step = (width - 2 * pad) / (len(prices) - 1)
    points = " ".join(f"{pad + i * step:.1f},{height - pad - (p - low) / span * (height - 2 * pad):.1f}"
                      for i, p in enumerate(prices))
    return {"points": points, "low": f"{low:.2f}", "high": f"{high:.2f}", "width": width, "height": height}
