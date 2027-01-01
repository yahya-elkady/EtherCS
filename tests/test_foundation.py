"""Step 2: settings, inventory paging and back-off, catalogue import, sample data, worker."""
import os
import unittest
from unittest.mock import patch

from support import SELLER, AppTestCase, Listing, Transaction, db

from ethercs import config, worker
from ethercs.cache import cache
from ethercs.catalog import importer, sample
from ethercs.models import Asset
from ethercs.orders import offers
from ethercs.steam import client


class Response:
    def __init__(self, body=None, status=200, headers=None):
        self.body, self.status_code, self.headers = body, status, headers or {}

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise client.requests.exceptions.HTTPError(response=self)


class Settings(unittest.TestCase):

    def test_deployed_environments_need_https_and_secrets(self):
        full = dict(DB_URI="x", SECRET_KEY="x", FERNET_KEY="x", REDIS_URL="x", BASE_URL="https://ethercs.test",
                    ALLOW_MOCK_PAYMENTS="1")
        with patch.dict(os.environ, full):
            production = config.load("production")
            self.assertTrue(production["SESSION_COOKIE_SECURE"])
            self.assertFalse(production["ALLOW_MOCK_PAYMENTS"])
        for broken in ({**full, "BASE_URL": "http://ethercs.test"}, {**full, "SECRET_KEY": ""}):
            with patch.dict(os.environ, broken), self.assertRaises(ValueError):
                config.load("production")
        with self.assertRaises(ValueError):
            config.load("prod")


class Inventory(AppTestCase):

    def page(self, asset, more=False):
        body = {"assets": [{"assetid": asset}], "descriptions": []}
        if more:
            body.update(more_items=1, last_assetid=asset)
        return Response(body)

    def test_reads_every_page_then_uses_the_cache(self):
        with patch.object(client.requests, "get", side_effect=[self.page("1", more=True), self.page("2")]) as get:
            first = client.fetch_inventory(5)
            self.assertEqual(client.fetch_inventory(5), first)
        self.assertEqual([a["assetid"] for a in first["assets"]], ["1", "2"])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args.kwargs["params"]["start_assetid"], "1")

    def test_rate_limit_pauses_all_steam_calls(self):
        with patch.object(client.requests, "get", return_value=Response(status=429)) as get:
            self.assertIsNone(client.fetch_inventory(5))
            self.assertIsNone(client.fetch_inventory(6))
        self.assertEqual(get.call_count, 1)
        self.assertTrue(cache().get("steam:cooldown"))

    def test_partial_inventory_is_not_returned(self):
        pages = [self.page("1", more=True), Response(status=403)]
        with patch.object(client.requests, "get", side_effect=pages):
            self.assertIsNone(client.fetch_inventory(5))


class Catalogue(AppTestCase):

    ITEMS = {
        "collection-set-x": {"name": "The X Collection", "contains": [{"id": "skin-1"}]},
        "skin-1": {"id": "skin-1", "name": "★ Knife (Factory New)", "image": "i", "stattrak": True,
                   "wear": {"name": "Factory New"}, "category": {"name": "Knives"}},
        "crate-1": {"id": "crate-1", "name": "Case", "image": "i"},
        "mystery-1": {"id": "mystery-1", "name": "Unknown kind", "image": "i"},
        "skin-2": {"id": "skin-2", "name": "ak", "image": "i"}, # "AK" is already stored
    }

    def test_import_adds_only_missing_known_items(self):
        self.assertEqual(importer.import_items(self.ITEMS), 2)
        self.assertEqual(importer.import_items(self.ITEMS), 0)
        knife = Asset.query.filter_by(name="★ Knife (Factory New)").one()
        self.assertEqual((knife.type, knife.category, knife.collection, knife.exterior),
                         ("Skin", "StarStatTrak", "The X Collection", "Factory New"))
        self.assertEqual(Asset.query.filter_by(name="Case").one().type, "Case")

    def test_sample_data_shows_in_the_market_once(self):
        self.assertEqual(sample.seed(), 4)
        self.assertEqual(sample.seed(), 0)
        self.assertIn("AK-47 | Redline", self.get(self.buyer, "/market").get_data(as_text=True))


class Worker(AppTestCase):

    def test_settles_a_sent_trade_without_the_extension(self):
        self.sale("TradeSent", trade_offer_id=99)
        offer = {"tradeofferid": "99", "is_our_offer": True, "accountid_other": 2, "trade_offer_state": 3,
                 "items_to_give": [{"appid": 730, "assetid": "555"}]}
        with patch.object(offers, "fetch_trade_info", return_value={"response": {"offer": offer}}):
            worker.run_once()
        self.assertEqual(self.row(Transaction).status, "Success")
        self.assertEqual(self.row(Listing).status, "Sold")

    def test_one_failing_job_does_not_stop_the_rest(self):
        ran = []
        with patch.object(worker, "JOBS", (lambda: 1 / 0, lambda: ran.append(SELLER))):
            worker.run_once()
        self.assertEqual(ran, [SELLER])
        db.session.remove()


if __name__ == "__main__":
    unittest.main()
