"""Shared setup. Everything runs on an in-memory SQLite database with throwaway keys."""
import logging
import os
import sys
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

# Set before importing the app: load_dotenv does not override these, so no real secret is used
os.environ.update(
    DB_URI="sqlite://", SECRET_KEY="test", FERNET_KEY=Fernet.generate_key().decode(),
    STEAM_API_KEY="test", ALLOW_MOCK_PAYMENTS="", BASE_URL="http://ethercs.com:3000", APP_ENV="test",
    REDIS_URL="", DEVELOPER_IDS="1", LOG_FILE="-",
    PRIVATE_KEY="0x" + "11" * 32, INFURA_URL="http://127.0.0.1:1", CONTRACT_ADDRESS="", CHAIN_ID="")
logging.basicConfig(handlers=[logging.NullHandler()]) # keep test output out of logs/app.log

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ethercs import create_app  # noqa: E402
from ethercs.crypto import encrypt  # noqa: E402
from ethercs.models import Asset, Listing, Order, SimulatedPayment, User, db, naive_now  # noqa: E402

app = create_app("test")

SITE = "http://ethercs.com:3000"
SELLER, BUYER, STRANGER = 1, 2, 3
STEAM_ID = {uid: 76561197960265728 + uid for uid in (SELLER, BUYER, STRANGER)}


def trade_link(uid):
    return f"https://steamcommunity.com/tradeoffer/new/?partner={uid}&token=abc"


def inventory(assetid="777", link=None):
    description = {"classid": "1", "instanceid": "0", "market_hash_name": "AK", "tradable": 1, "icon_url": "real"}
    if link:
        description["actions"] = [{"link": link}]
    return {"assets": [{"classid": "1", "instanceid": "0", "assetid": assetid}], "descriptions": [description]}


class AppTestCase(unittest.TestCase):
    """Seller 1 has listing 1 (asset 555, $100). Buyer 2 and stranger 3 own nothing."""

    def setUp(self):
        self.app = app
        self.app.config["ALLOW_MOCK_PAYMENTS"] = True
        self.app.extensions["ethercs_cache"].clear() # rate limits and cached inventories
        # No test may reach the real Steam
        offline = patch("ethercs.steam.client.requests.get", side_effect=AssertionError("a test called Steam"))
        offline.start()
        self.addCleanup(offline.stop)
        self.context = self.app.app_context()
        self.context.push()
        db.drop_all()
        db.create_all()
        for uid in STEAM_ID:
            db.session.add(User(id=uid, steam_id=STEAM_ID[uid], display_name=f"u{uid}", avatar="a",
                                profile_url="p", trade_link=encrypt(trade_link(uid)),
                                steam_api_key=encrypt("key")))
        db.session.add(Asset(id=1, name="AK", type="Skin", icon_url="i"))
        db.session.add(Listing(id=1, seller_id=SELLER, asset_id=1, assetid=555, price=100, icon_url="i"))
        db.session.commit()
        self.seller, self.buyer, self.stranger = (self.client(u) for u in (SELLER, BUYER, STRANGER))

    def tearDown(self):
        db.session.remove()
        self.context.pop()

    def client(self, uid):
        client = self.app.test_client()
        with client.session_transaction(base_url=SITE) as session:
            session["user_id"], session["steam_id"] = uid, str(STEAM_ID[uid])
            session["csrf_token"] = "token"
        return client

    def post(self, client, path, origin=SITE, token="token", **kwargs):
        headers = {"Origin": origin}
        if token:
            headers["X-CSRF-Token"] = token
        return client.post(path, base_url=SITE, headers=headers, **kwargs)

    def get(self, client, path):
        return client.get(path, base_url=SITE)

    def row(self, model, key=1):
        db.session.expire_all()
        return db.session.get(model, key)

    def sale(self, status, **values):
        """Order 1 for listing 1, already in the given status, with its payment held."""
        now = naive_now()
        db.session.add(SimulatedPayment(reference="sim_1", buyer_id=BUYER, seller_id=SELLER, amount=100,
                                        state="held"))
        db.session.add(Order(**{"id": 1, "buyer_id": BUYER, "seller_id": SELLER, "listing_id": 1,
                                "amount": 100, "payment_reference": "sim_1", "status": status,
                                "created_at": now, "funded_at": now, **values}))
        db.session.get(Listing, 1).status = "Locked"
        db.session.commit()
