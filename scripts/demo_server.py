"""
A throwaway EtherCS with a pretend Steam, for screenshots and browser tests.

    python scripts/demo_server.py [port]

It uses APP_ENV=test, a database in a temporary folder and generated keys: nothing from .env,
no real Steam, no real money. The sign-in shortcut /demo-login/<user id> exists only in this
script. It listens on 127.0.0.1 only.
"""
import os
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote

from cryptography.fernet import Fernet

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 3200
os.environ.update(
    APP_ENV="test", DB_URI="sqlite:///" + os.path.join(tempfile.mkdtemp(), "demo.db").replace("\\", "/"),
    SECRET_KEY=Fernet.generate_key().decode(), FERNET_KEY=Fernet.generate_key().decode(), STEAM_API_KEY="demo",
    BASE_URL=f"http://localhost:{PORT}", REDIS_URL="", DEVELOPER_IDS="", LOG_FILE="-", ALLOW_MOCK_PAYMENTS="1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import redirect, session  # noqa: E402

from ethercs import create_app  # noqa: E402
from ethercs.crypto import encrypt  # noqa: E402
from ethercs.models import Asset, BuyOrder, Listing, Order, Sale, SavedSearch, User, Watch, db, naive_now  # noqa: E402
from ethercs.orders import machine, offers, service  # noqa: E402
from ethercs.support import cases  # noqa: E402
from ethercs.trading import auctions, bargains  # noqa: E402

SELLER, BUYER = 1, 2
STEAM_ID = {SELLER: 76561197960265729, BUYER: 76561197960265730}


def art(hue, kind):
    """Original placeholder artwork: a simple shape per kind of item."""
    shape = {
        "Rifles": "M18 70 L60 58 L150 52 L214 55 L214 64 L150 68 L132 70 L124 104 L104 102 L108 72 L72 76 L40 98 L16 94Z",  # noqa: E501
        "Sniper Rifles": "M10 72 L58 60 L92 60 L92 46 L140 46 L140 60 L232 62 L232 68 L140 72 L128 96 L112 94 L116 74 L64 80 L28 100 L8 92Z",  # noqa: E501
        "Pistols": "M62 52 L182 52 L182 76 L124 78 L112 122 L80 120 L90 78 L62 74Z",
        "Knives": "M30 108 L88 78 C124 44 168 34 214 36 C190 66 154 88 104 94 L50 124Z",
    }[kind]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 160"><defs><linearGradient id="g" x1="0" x2="1">'
           f'<stop stop-color="hsl({hue},70%,62%)"/><stop offset="1" stop-color="hsl({(hue + 60) % 360},60%,38%)"/>'
           f'</linearGradient></defs><path fill="url(#g)" d="{shape}"/></svg>')
    return "data:image/svg+xml," + quote(svg)


# name, weapon type, rarity, colour, hue, price, float, seed, stickers
ITEMS = (
    ("AK-47 | Redline (Field-Tested)", "Rifles", "Classified", "#d32ce6", 350, "14.50", 0.1634, 661, ["Crown (Foil)"]),
    ("AK-47 | Redline (Field-Tested)", "Rifles", "Classified", "#d32ce6", 350, "17.90", 0.1512, 204, []),
    ("AK-47 | Redline (Field-Tested)", "Rifles", "Classified", "#d32ce6", 350, "13.10", 0.3120, 17, []),
    ("AWP | Asiimov (Field-Tested)", "Sniper Rifles", "Covert", "#eb4b4b", 28, "72.00", 0.2410, 112, []),
    ("Glock-18 | Water Elemental (Minimal Wear)", "Pistols", "Restricted", "#8847ff", 195, "9.25", 0.0912, 44, []),
    ("M4A1-S | Printstream (Field-Tested)", "Rifles", "Covert", "#eb4b4b", 265, "120.00", 0.2201, 903, []),
    ("USP-S | Cortex (Minimal Wear)", "Pistols", "Classified", "#d32ce6", 320, "6.40", 0.1102, 501, []),
    ("★ Karambit | Doppler (Factory New)", "Knives", "Covert", "#eb4b4b", 285, "940.00", 0.0121, 388, []),
)


def build():
    app = create_app("test", {"RATE_LIMIT_PER_MINUTE": 1000, "SESSION_COOKIE_SECURE": False})

    with app.app_context():
        db.create_all()
        for uid, name in ((SELLER, "Nadia"), (BUYER, "Omar")):
            db.session.add(User(
                id=uid, steam_id=STEAM_ID[uid], display_name=name, avatar=art(160 + uid * 60, "Knives"),
                profile_url="#", steam_api_key=encrypt("demo"),
                trade_link=encrypt(f"https://steamcommunity.com/tradeoffer/new/?partner={uid}&token=demo")))
        assets = {}
        for number, (name, kind, rarity, color, hue, price, value, seed, stickers) in enumerate(ITEMS, start=1):
            if name not in assets:
                assets[name] = Asset(name=name, type="Skin", weapon_type=kind, quality=rarity, color=color,
                                     min_float=0, max_float=1, icon_url=art(hue, kind))
                db.session.add(assets[name])
                db.session.flush()
            db.session.add(Listing(
                id=number, seller_id=SELLER, asset_id=assets[name].id, assetid=number, price=Decimal(price),
                icon_url=art(hue, kind), float_value=value, paint_seed=seed, wear=_wear(value),
                phase="Phase 2" if "Doppler" in name else None, stickers=[{"name": s} for s in stickers],
                created_at=naive_now() - timedelta(hours=20 - number)))
        db.session.commit()

        redline = assets["AK-47 | Redline (Field-Tested)"].id
        # orders 1-4: completed, in protection, accepted, paid
        for number, listing_id in enumerate((3, 7, 5, 4), start=1):
            service.place_order(listing_id, BUYER)
            if number == 4:
                continue
            service.accept(number)
            if number == 3:
                continue
            order = service.get_order(number)
            order.trade_offer_id = 1000 + number
            machine.transition(number, "SellerAccepted", "OfferSent", "steam")
            machine.transition(number, "OfferSent", "InProtection", "steam", delivered_at=naive_now())
            db.session.commit()
            if number == 1:
                machine.transition(number, "InProtection", "Frozen", "system", "Demo review")
                db.session.commit()
                service.resolve(number, "release", "Delivery confirmed")
        for days, price in ((40, "12.90"), (31, "13.40"), (22, "14.10"), (12, "13.80"), (4, "14.90")):
            order_id = 100 + days
            db.session.add(Sale(order_id=order_id, asset_id=redline, price=Decimal(price), float_value=0.17,
                                sold_at=naive_now() - timedelta(days=days)))
        db.session.add(Watch(user_id=BUYER, asset_id=redline, max_price=Decimal("15.00")))
        db.session.add(BuyOrder(user_id=SELLER, asset_id=redline, max_price=Decimal("12.00"), float_max=0.2))
        db.session.add(SavedSearch(user_id=SELLER, name="Low float AKs", query_string="q=ak&float_max=0.18"))
        db.session.commit()
        bargains.make(2, BUYER, Decimal("16.00"))
        auctions.start(6, SELLER, 72)
        auctions.bid(6, BUYER, Decimal("125.00"))

        # One dispute waiting for staff, on the order that is still only paid for
        open_case_on = Order.query.filter_by(status="Funded").first().id
        db.session.get(User, SELLER).role = "admin"
        cases.open_case(open_case_on, "The seller asked me to pay outside the site", opened_by=BUYER)
        db.session.commit()
        service.freeze(open_case_on, "A case was opened", "system")

    @app.route("/demo-login/<int:uid>")
    def demo_login(uid):
        if uid not in STEAM_ID:
            return "No such demo user", 404
        session.clear()
        session["user_id"], session["steam_id"] = uid, str(STEAM_ID[uid])
        return redirect("/")

    @app.route("/demo-advance/<int:order_id>/<int:days>")
    def demo_advance(order_id, days):
        """Runs an order's deadlines as if this many days had passed."""
        service.advance(order_id, at=naive_now() + timedelta(days=days))
        return service.get_order(order_id).status

    _pretend_steam()
    if os.environ.get("DEMO_ANVIL"):
        _use_local_chain(app, os.environ["DEMO_ANVIL"])
    return app


def _use_local_chain(app, url):
    """Deploys a test token and the escrow to a local chain, and pays through them from then on."""
    import json

    from eth_account import Account
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(url))
    assert w3.eth.chain_id == 31337, "a local test chain only"
    admin = w3.eth.accounts[0]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def deploy(name, *args):
        with open(os.path.join(root, "contracts", "out", f"{name}.sol", f"{name}.json")) as f:
            built = json.load(f)
        contract = w3.eth.contract(abi=built["abi"], bytecode=built["bytecode"]["object"])
        receipt = w3.eth.wait_for_transaction_receipt(contract.constructor(*args).transact({"from": admin}))
        return w3.eth.contract(address=receipt["contractAddress"], abi=built["abi"])

    verifier = Account.create()
    w3.provider.make_request("anvil_setBalance", [verifier.address, hex(10**20)])
    usdc = deploy("TestUSDC")
    escrow = deploy("EtherCSEscrow", usdc.address, admin, verifier.address, Account.create().address, 150)
    # the buyer is the local chain's fourth account
    w3.eth.wait_for_transaction_receipt(
        usdc.functions.mint(w3.eth.accounts[3], 10_000 * 10**6).transact({"from": admin}))
    app.config.update(PAYMENT_BACKEND="chain", CHAIN_ID=31337, CHAIN_RPC_URL=url, ESCROW_ADDRESS=escrow.address,
                      USDC_ADDRESS=usdc.address, CHAIN_VERIFIER_KEY=verifier.key.hex(), CHAIN_BLOCK="latest")


def _wear(value):
    from ethercs.steam.items import wear_of
    return wear_of(value)


def _pretend_steam():
    """Every offer is the right one and accepted; the trade is complete; the buyer holds the item."""
    from ethercs.escrow import routes as escrow_routes
    from ethercs.listings import routes as listing_routes

    def inventory(steam_id):
        owned = [("9001", ITEMS[0]), ("9002", ITEMS[3]), ("9003", ITEMS[4])]
        return {
            "assets": [{"classid": a, "instanceid": "0", "assetid": a} for a, _ in owned],
            "descriptions": [{"classid": a, "instanceid": "0", "market_hash_name": item[0], "name": item[0],
                              "tradable": 1, "icon_url": "demo"} for a, item in owned],
            "asset_properties": [{"assetid": a, "asset_properties": [
                {"propertyid": 1, "int_value": str(item[7])}, {"propertyid": 2, "float_value": str(item[6])}]}
                for a, item in owned],
        }

    def parse_with_art(raw, steam_id=None):
        from ethercs.steam.inventory import parse_and_sort_inventory
        parsed = parse_and_sort_inventory(raw, steam_id) or []
        pictures = {name: art(hue, kind) for name, kind, _, _, hue, *_ in ITEMS}
        for item in parsed:
            item["icon_url"] = pictures.get(item["market_name"], "")
        return parsed

    def offer_for(api_key, offer_id):
        order = service.Order.query.filter_by(trade_offer_id=int(offer_id)).first()
        listing = db.session.get(Listing, order.listing_id)
        return {"response": {"offer": {
            "tradeofferid": str(offer_id), "is_our_offer": True, "accountid_other": order.buyer_id,
            "trade_offer_state": 3, "tradeid": str(order.id),
            "items_to_give": [{"appid": 730, "assetid": str(listing.assetid)}]}}}

    def trade_for(api_key, trade_id):
        order = db.session.get(service.Order, int(trade_id))
        listing = db.session.get(Listing, order.listing_id)
        return {"response": {"trades": [{
            "tradeid": trade_id, "steamid_other": str(STEAM_ID[order.buyer_id]), "status": 3,
            "assets_given": [{"assetid": str(listing.assetid), "new_assetid": str(listing.assetid + 5000)}]}]}}

    listing_routes.fetch_inventory = inventory
    listing_routes.parse_and_sort_inventory = parse_with_art
    offers.fetch_trade_info, offers.fetch_trade_status = offer_for, trade_for
    service.fetch_inventory = lambda steam_id: None
    escrow_routes.fetch_inventory = lambda steam_id: None


if __name__ == "__main__":
    build().run(host="127.0.0.1", port=PORT, debug=False)
