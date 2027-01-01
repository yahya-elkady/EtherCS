"""
What makes one copy of an item different from another: float, paint seed, stickers and charms.

Steam's inventory gives float and seed as "asset properties" and everything else in the item
certificate (property 6), the same bytes a CS2 inspect link carries.
"""
import re
import struct

PROPERTY_SEED, PROPERTY_FLOAT, PROPERTY_CERTIFICATE = 1, 2, 6

# Float ranges of the five wear names
WEARS = (("FN", "Factory New", 0.07), ("MW", "Minimal Wear", 0.15), ("FT", "Field-Tested", 0.38),
         ("WW", "Well-Worn", 0.45), ("BS", "Battle-Scarred", 1.0))

# Doppler and Gamma Doppler finishes are told apart only by their paint index
PHASES = {
    415: "Ruby", 416: "Sapphire", 417: "Black Pearl", 418: "Phase 1", 419: "Phase 2", 420: "Phase 3",
    421: "Phase 4", 568: "Emerald", 569: "Phase 1", 570: "Phase 2", 571: "Phase 3", 572: "Phase 4",
}


def wear_of(float_value):
    if float_value is None:
        return None
    return next(short for short, _, upper in WEARS if float_value < upper or upper == 1.0)


def _fields(data):
    """The (field number, wire type, value) triples of a protobuf message."""
    position = 0

    def varint():
        nonlocal position
        value = shift = 0
        while True:
            byte = data[position]
            position += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7

    while position < len(data):
        key = varint()
        number, wire = key >> 3, key & 7
        if wire == 0:
            yield number, wire, varint()
        elif wire == 2:
            length = varint()
            if position + length > len(data):
                raise ValueError("truncated message")
            yield number, wire, data[position:position + length]
            position += length
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            if position + size > len(data):
                raise ValueError("truncated message")
            yield number, wire, data[position:position + size]
            position += size
        else:
            raise ValueError("unknown wire type")


def _float32(raw):
    return struct.unpack("<f", raw)[0]


def _attachment(raw):
    """A sticker or a charm."""
    values = {number: value for number, _, value in _fields(raw)}
    return {"slot": values.get(1, 0), "id": values.get(2, 0),
            "wear": round(_float32(values[3]), 4) if 3 in values else 0.0,
            "pattern": values.get(10)}


def decode_certificate(hex_text):
    """
    The item data in a certificate: a key byte every byte is XORed with, a protobuf message,
    and a 4 byte checksum (not verified: the data only describes, it never moves money).
    None if it cannot be read.
    """
    try:
        raw = bytes.fromhex(hex_text)
        data = bytes(b ^ raw[0] for b in raw)[1:-4]
        item = {"paint_index": None, "paint_seed": None, "float_value": None, "stickers": [], "charms": []}
        for number, _, value in _fields(data):
            if number == 4:
                item["paint_index"] = value
            elif number == 7:
                item["float_value"] = _float32(value.to_bytes(4, "little"))
            elif number == 8:
                item["paint_seed"] = value
            elif number == 12:
                item["stickers"].append(_attachment(value))
            elif number == 20:
                item["charms"].append(_attachment(value))
        return item
    except (ValueError, IndexError, OverflowError, struct.error):
        return None


def _names(description, block_id):
    """Sticker or charm names from the description's HTML, which is the only place Steam names them."""
    for line in description.get("descriptions") or []:
        html = line.get("value") or ""
        if f'id="{block_id}"' in html:
            found = re.search(r'title="[^":]+: ([^"]*)"', html)
            return [n.strip() for n in found.group(1).split(",")] if found else []
    return []


def property_values(properties):
    """{property id: value} for one asset's entry in the inventory's asset_properties."""
    values = {}
    for entry in properties or []:
        for key in ("float_value", "int_value", "string_value"):
            if key in entry:
                values[entry.get("propertyid")] = entry[key]
    return values


def item_details(description, properties):
    values = property_values(properties)
    certificate = decode_certificate(values.get(PROPERTY_CERTIFICATE) or "") or {}

    float_value = values.get(PROPERTY_FLOAT, certificate.get("float_value"))
    seed = values.get(PROPERTY_SEED, certificate.get("paint_seed"))
    float_value = float(float_value) if float_value is not None else None
    paint_index = certificate.get("paint_index")
    name = description.get("market_hash_name") or ""

    def named(attachments, names):
        if attachments and len(attachments) == len(names):
            return [{**a, "name": n} for a, n in zip(attachments, names, strict=True)]
        if names:
            return [{"name": n} for n in names]
        return attachments

    return {
        "float_value": float_value,
        "paint_seed": int(seed) if seed is not None else None,
        "paint_index": paint_index,
        "phase": PHASES.get(paint_index) if "Doppler" in name else None,
        "wear": wear_of(float_value),
        "stattrak": "StatTrak™" in name,
        "souvenir": name.startswith("Souvenir "),
        "stickers": named(certificate.get("stickers") or [], _names(description, "sticker_info")),
        "charms": named(certificate.get("charms") or [], _names(description, "keychain_info")),
    }


def differs(listed_float, listed_seed, properties):
    """True only if the delivered copy is visibly another one."""
    values = property_values(properties)
    got_float, got_seed = values.get(PROPERTY_FLOAT), values.get(PROPERTY_SEED)
    if listed_float is not None and got_float is not None and abs(float(got_float) - listed_float) > 1e-6:
        return True
    return listed_seed is not None and got_seed is not None and int(got_seed) != listed_seed
