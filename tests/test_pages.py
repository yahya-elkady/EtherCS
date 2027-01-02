"""Step 9: search and filters, cart, watchlist, bulk listing, order page and error pages."""
import unittest
from unittest.mock import patch

from support import BUYER, SELLER, AppTestCase, Listing, db, inventory

from ethercs.listings.search import PAGE_SIZE
from ethercs.models import Asset, Watch
from ethercs.orders import machine as m
from ethercs.orders.queries import escrow_totals, seller_gets, seller_record


class Market(AppTestCase):

    def setUp(self):
        super().setUp()
        db.session.get(Asset, 1).name = "AK-47 | Redline (Field-Tested)"
        listing = db.session.get(Listing, 1)
        listing.float_value, listing.wear, listing.paint_seed = 0.1634, "FT", 661
        listing.stickers = [{"name": "Crown (Foil)"}]
        db.session.add(Listing(id=2, seller_id=SELLER, asset_id=1, assetid=556, price=9, icon_url="i",
                               float_value=0.30, wear="FT", paint_seed=5))
        db.session.commit()

    def found(self, query):
        page = self.get(self.buyer, f"/market?{query}").get_data(as_text=True)
        return [i for i in (1, 2) if f'href="/listing/{i}"' in page]

    def test_filters(self):
        cases = {
            "": [1, 2], "q=ak+redline": [1, 2], "q=awp": [], "q=%25": [], "float_min=0.15&float_max=0.18": [1],
            "float_min=0,15&float_max=0,18": [1], "wear=FN": [], "wear=FT&seed=5": [2], "sticker=crown": [1],
            "price_max=10": [2], "stattrak=1": [], "price_min=nan&seed=x&page=-4": [1, 2],
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual(self.found(query), expected)

    def test_pages_are_limited(self):
        for number in range(3, PAGE_SIZE + 5):
            db.session.add(Listing(id=number, seller_id=SELLER, asset_id=1, assetid=number, price=50, icon_url="i"))
        db.session.commit()
        page = self.get(self.buyer, "/market").get_data(as_text=True)
        self.assertEqual(page.count('class="card"'), PAGE_SIZE)
        self.assertIn('href="/market?page=2">Load more', page)

    def test_item_and_listing_pages(self):
        for path in ("/listing/1", "/market/item/1/"):
            self.assertEqual(self.get(self.buyer, path).status_code, 200, path)
        self.assertEqual(self.get(self.buyer, "/listing/99").status_code, 404)
        self.assertIn(b"Not found", self.get(self.buyer, "/nowhere").data)
        self.assertTrue(self.get(self.buyer, "/api/nowhere").is_json)


class CartAndWatchlist(AppTestCase):

    def add(self, client, listing_id=1):
        return self.post(client, "/cart/add", data={"listing_id": listing_id, "csrf_token": "token",
                                                    "next": "//evil.example"})

    def test_cart(self):
        response = self.add(self.buyer)
        self.assertEqual((response.status_code, response.headers["Location"]), (302, "/cart"))
        self.assertIn(b'data-ids="1"', self.get(self.buyer, "/cart").data)
        self.assertEqual(self.add(self.seller).status_code, 409)  # your own item
        db.session.get(Listing, 1).status = "Sold"
        db.session.commit()
        self.assertIn(b"sold or removed", self.get(self.buyer, "/cart").data)

    def test_watch(self):
        data = {"asset_id": 1, "max_price": "90", "csrf_token": "token"}
        self.post(self.buyer, "/watch", data=data)
        self.post(self.buyer, "/watch", data={**data, "max_price": "80"})
        self.assertEqual([(w.user_id, int(w.max_price)) for w in Watch.query], [(BUYER, 80)])
        self.assertIn(b"under $80.00", self.get(self.buyer, "/watchlist").data)
        self.post(self.buyer, "/watch", data={**data, "remove": "1"})
        self.assertEqual(Watch.query.count(), 0)


class SellingAndOrders(AppTestCase):

    def test_bulk_listing_is_all_or_nothing(self):
        raw = inventory()
        raw["assets"].append({"classid": "1", "instanceid": "0", "assetid": "778"})
        data = {"assetid": ["777", "778"], "price_777": "5", "price_778": "-1", "csrf_token": "token"}
        with patch("ethercs.listings.routes.fetch_inventory", return_value=raw):
            self.assertEqual(self.post(self.seller, "/inventory/list", data=data).status_code, 400)
            self.assertEqual(Listing.query.count(), 1)
            self.post(self.seller, "/inventory/list", data={**data, "price_778": "6"})
        self.assertEqual(Listing.query.count(), 3)

    def test_inventory_says_when_steam_fails(self):
        with patch("ethercs.listings.routes.fetch_inventory", return_value=None):
            self.assertIn(b"Steam did not give us your inventory", self.get(self.seller, "/inventory/").data)

    def test_order_page_is_for_its_two_parties(self):
        self.sale(m.FUNDED)
        self.assertIn(b"Accept sale", self.get(self.seller, "/orders/1").data)
        self.assertNotIn(b"Accept sale", self.get(self.buyer, "/orders/1").data)
        self.assertEqual(self.get(self.stranger, "/orders/1").status_code, 404)

    def test_fee_record_and_proof(self):
        self.assertEqual(str(seller_gets("100", 150)), "98.50")
        self.assertEqual(str(seller_gets("0.01", 150)), "0.01")
        self.sale(m.FUNDED)
        self.assertTrue(escrow_totals()["matches"])
        self.assertIsNone(seller_record(SELLER)["delivery_rate"])


if __name__ == "__main__":
    unittest.main()


class TimedOutPurchase(AppTestCase):
    def test_the_buyer_can_look_up_their_order_and_nobody_else_can(self):
        self.assertIsNone(self.get(self.buyer, "/api/listing-order/1").get_json()["order_id"])
        self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1})

        self.assertIsNotNone(self.get(self.buyer, "/api/listing-order/1").get_json()["order_id"])
        self.assertIsNone(self.get(self.seller, "/api/listing-order/1").get_json()["order_id"])
