"""Run with: python -m unittest discover tests   (uses an in-memory database, never yours)."""
import logging
import os
import sys
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

# Set before importing the app: load_dotenv does not override these
os.environ.update(DB_URI="sqlite://", SECRET_KEY="test", FERNET_KEY=Fernet.generate_key().decode(),
                  STEAM_API_KEY="test", ALLOW_MOCK_PAYMENTS="")
logging.basicConfig(handlers=[logging.NullHandler()]) # keep test output out of logs/app.log
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as ethercs
from app_encryption import encrypt
from app_models import db, User, Asset, Listing, Transaction

SITE = "http://ethercs.com:3000"
SELLER_STEAM, BUYER_STEAM = 76561197960265729, 76561197960265730


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.app = ethercs.app
        self.app.config["ALLOW_MOCK_PAYMENTS"] = True
        self.context = self.app.app_context()
        self.context.push()
        db.drop_all()
        db.create_all()
        for uid, steam_id in ((1, SELLER_STEAM), (2, BUYER_STEAM)):
            db.session.add(User(id=uid, steam_id=steam_id, display_name="u", avatar="a", profile_url="p",
                                trade_link=encrypt("https://steamcommunity.com/tradeoffer/new/?partner=2&token=abc"),
                                steam_api_key=encrypt("key")))
        db.session.add(Asset(id=1, name="AK", type="Skin", icon_url="i"))
        db.session.add(Listing(id=1, seller_id=1, asset_id=1, assetid=555, price=10, icon_url="i"))
        db.session.commit()
        self.seller, self.buyer = self.client(1, SELLER_STEAM), self.client(2, BUYER_STEAM)

    def tearDown(self):
        db.session.remove()
        self.context.pop()

    def client(self, user_id, steam_id):
        client = self.app.test_client()
        with client.session_transaction(base_url=SITE) as session:
            session["user_id"], session["steam_id"] = user_id, str(steam_id)
        return client

    def post(self, client, path, origin=SITE, **kwargs):
        return client.post(path, base_url=SITE, headers={"Origin": origin}, **kwargs)

    def listing(self):
        db.session.expire_all()
        return db.session.get(Listing, 1)

    def test_only_owner_can_edit_or_delete(self):
        form = {"listing_id": 1, "new_price": "1.00", "seller_id": 2}
        self.assertEqual(self.post(self.buyer, "/my-listings/edit", data=form).status_code, 404)
        self.assertEqual(self.post(self.buyer, "/my-listings/delete", data=form).status_code, 404)
        self.assertEqual((self.listing().price, self.listing().status), (10, "Active"))
        self.post(self.seller, "/my-listings/delete", data=form)
        self.assertEqual(self.listing().status, "Removed")

    def test_bad_prices_rejected(self):
        for price in ("-1", "0", "nan", "inf", "1.001", "abc", "1e20"):
            response = self.post(self.seller, "/my-listings/edit", data={"listing_id": 1, "new_price": price})
            self.assertEqual(response.status_code, 400, price)

    def test_listing_uses_steam_inventory_not_form(self):
        raw = {"assets": [{"classid": "1", "instanceid": "0", "assetid": "777"}],
               "descriptions": [{"classid": "1", "instanceid": "0", "market_hash_name": "AK", "tradable": 1,
                                 "icon_url": "real"}]}
        with patch.object(ethercs, "fetch_inventory", return_value=raw):
            form = {"assetid": "888", "price": "5", "market_name": "AK"}
            self.assertEqual(self.post(self.seller, "/inventory/list", data=form).status_code, 400)
            form.update(assetid="777", icon_url="evil", inspect_link="javascript:alert(1)")
            self.assertEqual(self.post(self.seller, "/inventory/list", data=form).status_code, 302)
        listing = Listing.query.filter_by(assetid=777).one()
        self.assertTrue(listing.icon_url.endswith("/real"))
        self.assertIsNone(listing.inspect_link)

    def test_pages_render(self):
        for path in ("/", "/market", "/market/item/1/", "/my-listings/", "/my-sales", "/my-purchases", "/settings"):
            self.assertEqual(self.seller.get(path, base_url=SITE).status_code, 200, path)

    def test_cross_site_post_blocked(self):
        response = self.post(self.seller, "/my-listings/delete", origin="http://evil.test", data={"listing_id": 1})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.listing().status, "Active")

    def test_buy_rules(self):
        buy = lambda c: self.post(c, "/api/buy-listing", json={"listing_id": 1}).status_code
        self.app.config["ALLOW_MOCK_PAYMENTS"] = False
        self.assertEqual(buy(self.buyer), 503)
        self.app.config["ALLOW_MOCK_PAYMENTS"] = True
        self.assertEqual(buy(self.seller), 403)
        self.assertEqual(buy(self.buyer), 200)
        self.assertEqual(buy(self.buyer), 409)
        self.assertEqual((self.listing().status, Transaction.query.count()), ("Locked", 1))

    def test_trade_flow_trusts_steam_not_client(self):
        self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1})
        sent = {"transaction_id": "1", "trade_offer_id": "99"}
        self.assertEqual(self.post(self.seller, "/api/send-trade-response", json=sent).status_code, 409)
        self.assertEqual(self.post(self.buyer, "/api/accept-trade/1").status_code, 403)
        self.assertEqual(self.post(self.seller, "/api/accept-trade/1").status_code, 200)
        self.assertEqual(self.post(self.seller, "/api/send-trade-response", json=sent).status_code, 200)

        offer = {"tradeofferid": "99", "is_our_offer": True, "accountid_other": 2,
                 "items_to_give": [{"appid": 730, "assetid": "555"}], "trade_offer_state": 2}
        claim = [{"offer_id": "99", "state": 3}]

        def process(client, steam_offer):
            with patch.object(ethercs, "fetch_trade_info", return_value={"response": {"offer": steam_offer}}):
                self.post(client, "/api/me/process-matching-offers", origin=ethercs.EXTENSION_ORIGIN, json=claim)
            db.session.expire_all()
            return db.session.get(Transaction, 1).status

        self.assertEqual(process(self.seller, offer), "TradeSent") # client claims accepted, Steam says active
        accepted = {**offer, "trade_offer_state": 3}
        self.assertEqual(process(self.buyer, accepted), "TradeSent") # not the seller
        self.assertEqual(process(self.seller, {**accepted, "items_to_give": [{"appid": 730, "assetid": "1"}]}), "TradeSent")
        self.assertEqual(process(self.seller, accepted), "Success")
        self.assertEqual(self.listing().status, "Sold")
        self.assertEqual(self.post(self.seller, "/api/accept-trade/1").status_code, 409)

    def test_login_rejects_response_for_another_site(self):
        claimed = f"https://steamcommunity.com/openid/id/{SELLER_STEAM}"
        with self.app.test_request_context(base_url=SITE):
            good = {"openid.mode": "id_res", "openid.op_endpoint": ethercs.STEAM_OPENID_URL,
                    "openid.claimed_id": claimed, "openid.identity": claimed,
                    "openid.return_to": ethercs.steam_return_url(),
                    "openid.signed": "signed,op_endpoint,claimed_id,identity,return_to,response_nonce"}
            with patch.object(ethercs.requests, "post") as steam:
                steam.return_value.text = "ns:x\nis_valid:true\n"
                self.assertEqual(ethercs.verify_steam_login(good), str(SELLER_STEAM))
                self.assertIsNone(ethercs.verify_steam_login({**good, "openid.return_to": "http://evil.test/"}))
                self.assertIsNone(ethercs.verify_steam_login({**good, "openid.identity": "x/1"}))


if __name__ == "__main__":
    unittest.main()
