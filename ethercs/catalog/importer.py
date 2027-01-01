"""
Fills the `assets` table from ByMykel's CS2 item list (https://github.com/ByMykel/CSGO-API).
Items are matched by name, so it is safe to run again.
"""
import json
import logging

import requests

from ethercs.models import Asset, db

SOURCE_URL = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/all.json"

TYPES = {"crate": "Case", "music_kit": "Music Kit", "keychain": "Charm"}
BATCH_SIZE = 1000


def read_source(path=None):
    """The item list from a local file, or downloaded."""
    if path:
        with open(path, encoding="utf-8") as file:
            return json.load(file)
    response = requests.get(SOURCE_URL, timeout=60)
    response.raise_for_status()
    return response.json()


def _name_of(value):
    return value.get("name") if isinstance(value, dict) else value


def _collections(items):
    """Maps item and crate ids to the collection that contains them."""
    found = {}
    for key, item in items.items():
        if key.startswith("collection-"):
            for member in (item.get("contains") or []) + (item.get("crates") or []):
                if member.get("id"):
                    found[member["id"]] = item.get("name")
    return found


def _category(item, name):
    if item.get("souvenir"):
        return "Souvenir"
    star = name.strip().startswith("★")
    if item.get("stattrak"):
        return "StarStatTrak" if star else "StatTrak"
    return "Star" if star else "Normal"


def to_asset(item, collections):
    """The column values for one source item, or None if it is not something we trade."""
    item_id, name = item.get("id", ""), item.get("name")
    prefix = item_id.split("-")[0].lower()
    item_type = TYPES.get(prefix, prefix.capitalize())
    if not name or not item.get("image") or item_type not in Asset.type.type.enums:
        return None

    own = item.get("collections")
    if item_type in ("Charm", "Agent") and own:
        collection = own[0].get("name")
    else:
        collection = collections.get(item.get("skin_id") or item_id)

    rarity = item.get("rarity") or {}
    asset = {
        "name": name,
        "type": item_type,
        "category": _category(item, name),
        "quality": rarity.get("name"),
        "color": rarity.get("color"),
        "weapon_type": _name_of(item.get("category")),
        "skin": _name_of(item.get("pattern")),
        "exterior": _name_of(item.get("wear")),
        "collection": collection,
        "team": _name_of(item.get("team")),
        "min_float": item.get("min_float"),
        "max_float": item.get("max_float"),
        "icon_url": item["image"],
    }
    if item_type == "Sticker":
        crates = item.get("crates") or []
        asset.update(
            sticker_capsule=crates[0].get("name") if crates else None,
            sticker_effect=item.get("effect"),
            sticker_type=item.get("type"),
            sticker_event=_name_of(item.get("tournament_event") or item.get("tournament")),
            sticker_team=_name_of(item.get("tournament_team")),
            sticker_player=_name_of(item.get("tournament_player")),
        )
    return asset


def import_items(items):
    """Adds new items and updates changed ones. Returns how many were added."""
    collections = _collections(items)
    known = {asset.name.casefold(): asset for asset in Asset.query}
    added = changed = 0

    for key, item in items.items():
        if key.startswith("collection"):
            continue
        values = to_asset(item, collections)
        if not values:
            continue
        name = values["name"].casefold()  # MySQL compares names ignoring case
        asset = known.get(name)
        if asset is None:
            known[name] = asset = Asset(**values)
            db.session.add(asset)
            added += 1
            changed += 1
        else:
            for column in ("quality", "color", "collection", "min_float", "max_float", "icon_url"):
                new = values[column]
                old = getattr(asset, column)
                if new is not None and (float(old) != float(new) if column.endswith("float") and old is not None
                                        else old != new):
                    setattr(asset, column, new)
                    changed += 1
        if changed >= BATCH_SIZE:
            db.session.commit()
            changed = 0

    db.session.commit()
    logging.info("Catalogue import added %s items", added)
    return added
