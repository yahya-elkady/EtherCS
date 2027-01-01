"""Sample items and listings, so a new developer sees a working market."""
from decimal import Decimal

from ethercs.catalog.importer import import_items
from ethercs.models import Asset, Listing, User, db

DEMO_STEAM_ID = 76561190000000001 # below the real SteamID64 range, so it cannot be anyone
IMAGE = "/static/sample-item.svg"

ITEMS = (
    ("AK-47 | Redline (Field-Tested)", "Rifles", "Field-Tested", "Classified", "#d32ce6", "14.50"),
    ("AWP | Asiimov (Battle-Scarred)", "Rifles", "Battle-Scarred", "Covert", "#eb4b4b", "72.00"),
    ("Glock-18 | Water Elemental (Minimal Wear)", "Pistols", "Minimal Wear", "Restricted", "#8847ff", "9.25"),
    ("M4A1-S | Printstream (Field-Tested)", "Rifles", "Field-Tested", "Covert", "#eb4b4b", "120.00"),
)

DETAILS = (
    {"float_value": 0.1634, "wear": "FT", "paint_seed": 661, "stickers": [{"name": "Crown (Foil)"}]},
    {"float_value": 0.6120, "wear": "BS", "paint_seed": 112},
    {"float_value": 0.0912, "wear": "MW", "paint_seed": 44},
    {"float_value": 0.2201, "wear": "FT", "paint_seed": 903, "stattrak": True},
)


def seed():
    """Adds the sample data once. Returns how many listings were added."""
    import_items({
        f"skin-sample-{number}": {
            "id": f"skin-sample-{number}", "name": name, "image": IMAGE,
            "category": {"name": weapon}, "wear": {"name": wear},
            "rarity": {"name": rarity, "color": color},
        }
        for number, (name, weapon, wear, rarity, color, _) in enumerate(ITEMS)
    })

    if User.query.filter_by(steam_id=DEMO_STEAM_ID).first():
        return 0

    seller = User(steam_id=DEMO_STEAM_ID, display_name="Demo seller", avatar=IMAGE, profile_url="#")
    db.session.add(seller)
    db.session.flush()

    for number, (name, *_, price) in enumerate(ITEMS):
        asset = Asset.query.filter_by(name=name).one()
        db.session.add(Listing(seller_id=seller.id, asset_id=asset.id, assetid=number + 1,
                               price=Decimal(price), icon_url=asset.icon_url, **DETAILS[number]))
    db.session.commit()
    return len(ITEMS)
