"""Step 8: float, seed, stickers, inspect links, price history and the delivered copy."""
import struct
import unittest
from decimal import Decimal
from unittest.mock import patch

from support import AppTestCase, Listing, Order, db, inventory

from ethercs.catalog.importer import import_items
from ethercs.listings.prices import suggested_price
from ethercs.models import Asset, Sale
from ethercs.orders import machine as m
from ethercs.orders import offers, service
from ethercs.steam.inventory import parse_and_sort_inventory
from ethercs.steam.items import decode_certificate, differs, item_details, wear_of


def varint(value):
    out = bytearray()
    while value >= 0x80:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    return bytes(out + bytes([value]))


def field(number, value):
    if isinstance(value, float):
        return varint(number << 3 | 5) + struct.pack("<f", value)
    if isinstance(value, bytes):
        return varint(number << 3 | 2) + varint(len(value)) + value
    return varint(number << 3) + varint(value)


def certificate(key=0):
    sticker = field(1, 2) + field(2, 4567) + field(3, 0.25)
    message = (field(3, 7) + field(4, 418) + field(7, int.from_bytes(struct.pack("<f", 0.17), "little"))
               + field(8, 661) + field(12, sticker) + field(20, field(2, 9) + field(10, 12345)))
    return bytes(b ^ key for b in b"\x00" + message + b"\x01\x02\x03\x04").hex().upper()


STICKERS = {"value": '<br><div id="sticker_info"><img title="Sticker: Crown (Foil)"></div>'}
PROPERTIES = [{"propertyid": 1, "int_value": "661"}, {"propertyid": 2, "float_value": "0.1700000017881393"},
              {"propertyid": 6, "string_value": certificate(0x5A)}]


class ItemData(unittest.TestCase):

    def test_certificate_with_and_without_a_key(self):
        for key in (0, 0x5A):
            item = decode_certificate(certificate(key))
            self.assertEqual((item["paint_index"], item["paint_seed"]), (418, 661))
            self.assertAlmostEqual(item["float_value"], 0.17, places=6)
            self.assertEqual((item["stickers"][0]["id"], item["stickers"][0]["wear"]), (4567, 0.25))
            self.assertEqual(item["charms"][0]["pattern"], 12345)

    def test_rubbish_is_not_a_certificate(self):
        for text in ("", "zz", "00", "00FFFFFFFFFF", "0012FF01020304"):
            self.assertIn(decode_certificate(text), (None, decode_certificate("0000000000")), text)

    def test_details_name_the_stickers_and_the_phase(self):
        details = item_details({"market_hash_name": "StatTrak™ ★ Karambit | Doppler", "descriptions": [STICKERS]},
                               PROPERTIES)
        self.assertEqual((details["paint_seed"], details["wear"], details["phase"], details["stattrak"]),
                         (661, "FT", "Phase 1", True))
        self.assertEqual(details["stickers"][0]["name"], "Crown (Foil)")

    def test_wear_boundaries(self):
        self.assertEqual([wear_of(f) for f in (0.0, 0.07, 0.15, 0.38, 0.45, 1.0, None)],
                         ["FN", "MW", "FT", "WW", "BS", "BS", None])

    def test_inspect_link_blanks_are_filled_or_the_link_is_dropped(self):
        raw = inventory(link="steam://run/730//+csgo_econ_action_preview%20%propid:6%")
        self.assertIsNone(parse_and_sort_inventory(raw, "1")[0]["inspect_link"])
        raw["asset_properties"] = [{"assetid": "777", "asset_properties": PROPERTIES}]
        self.assertTrue(parse_and_sort_inventory(raw, "1")[0]["inspect_link"].endswith(certificate(0x5A)))

    def test_another_copy_is_noticed(self):
        self.assertFalse(differs(0.1700000017881393, 661, PROPERTIES))
        self.assertTrue(differs(0.16, 661, PROPERTIES))
        self.assertTrue(differs(None, 660, PROPERTIES))
        self.assertFalse(differs(0.16, 661, None))  # no data is not a contradiction


class ListingDetails(AppTestCase):

    def test_listing_keeps_the_copys_data_from_steam(self):
        raw = inventory()
        raw["asset_properties"] = [{"assetid": "777", "asset_properties": PROPERTIES}]
        with patch("ethercs.listings.routes.fetch_inventory", return_value=raw):
            response = self.post(self.seller, "/inventory/list",
                                 data={"assetid": "777", "price": "5", "csrf_token": "token", "float_value": "0.001"})
        self.assertEqual(response.status_code, 302)
        listing = Listing.query.filter_by(assetid=777).one()
        self.assertEqual((listing.paint_seed, listing.wear), (661, "FT"))
        self.assertAlmostEqual(listing.float_value, 0.17, places=6)

    def test_release_records_the_sale_and_suggests_it(self):
        self.assertEqual(suggested_price(1), (Decimal("100.00"), "cheapest listing here"))
        self.sale(m.FROZEN)
        self.assertTrue(service.resolve(1, "release", "test"))
        self.assertEqual(Sale.query.one().price, Decimal("100.00"))
        self.assertIn("last 1 sales", suggested_price(1)[1])

    def test_a_refund_is_not_a_sale(self):
        self.sale(m.FROZEN)
        service.resolve(1, "refund", "test")
        self.assertEqual(Sale.query.count(), 0)

    def test_delivery_of_another_copy_freezes(self):
        db.session.get(Listing, 1).float_value = 0.01
        self.sale(m.OFFER_SENT, trade_offer_id=99)
        offer = {"tradeofferid": "99", "is_our_offer": True, "accountid_other": 2, "trade_offer_state": 3,
                 "tradeid": "5", "items_to_give": [{"appid": 730, "assetid": "555"}]}
        trade = {"response": {"trades": [{"tradeid": "5", "steamid_other": str(76561197960265730), "status": 3,
                                          "assets_given": [{"assetid": "555", "new_assetid": "8"}]}]}}
        held = {"assets": [{"assetid": "8"}], "descriptions": [],
                "asset_properties": [{"assetid": "8", "asset_properties": PROPERTIES}]}
        with (patch.object(offers, "fetch_trade_info", return_value={"response": {"offer": offer}}),
              patch.object(offers, "fetch_trade_status", return_value=trade),
              patch.object(service, "fetch_inventory", return_value=held)):
            service.advance(1)
        self.assertEqual(self.row(Order).status, "Frozen")

    def test_import_updates_what_changed(self):
        item = {"id": "skin-1", "name": "AK | X", "image": "a", "rarity": {"name": "Covert"}, "max_float": 0.8}
        self.assertEqual(import_items({"skin-1": item}), 1)
        self.assertEqual(import_items({"skin-1": {**item, "rarity": {"name": "Classified"}, "max_float": 0.9}}), 0)
        asset = Asset.query.filter_by(name="AK | X").one()
        self.assertEqual((asset.quality, float(asset.max_float)), ("Classified", 0.9))


if __name__ == "__main__":
    unittest.main()
