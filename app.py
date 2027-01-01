from flask import Flask, redirect, url_for, session, request, jsonify, render_template
from flask_migrate import Migrate

from app_fetch import fetch_steam_info, fetch_inventory, fetch_trade_info
from app_config import Config
from app_encryption import encrypt, decrypt
from app_steam import parse_and_sort_inventory, validate_trade_url
from app_offers import offer_outcome
from app_security import protect_request, csrf_token, EXTENSION_ORIGIN
from app_payments import payments
from app_models import db, UsedNonce
from app_db import (
    is_user, update_last_login, create_user, get_user_by_user_id, get_user_by_steam_id,
    insert_listing, build_listings_by_seller, update_listing_price, remove_listing,
    get_asset_data_by_name, get_asset_data_by_id, get_listings_by_asset, build_marketplace_data,
    update_user_settings, get_listing_by_id, purchase_listing,
    get_sales_by_user_id, get_purchases_by_user_id, get_transaction_by_id, build_trade_payload,
    advance_transaction, get_pending_trades_by_user, get_sent_transaction, settle_transaction,
    is_listing
)

from datetime import datetime, timedelta, UTC
from decimal import Decimal, InvalidOperation
from functools import wraps
from sqlalchemy.exc import IntegrityError
import hashlib
import re
import requests
import logging

# LOGGING INITIALIZATION
logging.basicConfig(
    filename='logs/app.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# CONSTANTS
STEAM_OPENID_URL = "https://steamcommunity.com/openid/login"
BASE_URL = Config.BASE_URL
DEVELOPER_IDS = {1, 2}
CLAIMED_ID_PATTERN = re.compile(r"https://steamcommunity\.com/openid/id/(\d{17})")
MAX_PRICE = Decimal("99999999.99")

app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app) # Initialize DB
migrate = Migrate(app, db) # Initialize Flask-Migrates
with app.app_context():
    db.create_all()

app.before_request(protect_request)
app.context_processor(lambda: {"csrf_token": csrf_token})

def parse_price(raw):
    try:
        price = Decimal(raw)
    except (InvalidOperation, TypeError):
        return None
    if not price.is_finite() or not Decimal("0.01") <= price <= MAX_PRICE:
        return None
    if price != price.quantize(Decimal("0.01")):
        return None
    return price

def owned_transaction(transaction_id):
    """The transaction, if the logged-in user is its seller."""
    transaction = get_transaction_by_id(transaction_id)
    if transaction and transaction.seller_id == session.get("user_id"):
        return transaction
    return None

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper

def authorization_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify(success=False, reason="Not Authorized"), 401
        return f(*args, **kwargs)
    return wrapper

def developer_only(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('home'))
        if session.get('user_id') not in DEVELOPER_IDS:
            return redirect(url_for('home'))
        return f(*args, **kwargs)
    return wrapper

@app.route("/")
def home():
    user = get_user_by_user_id(session.get('user_id'))
    return render_template('home.html', user=user)

### USER DASHBOARD SECTIONS START ###
@app.route("/inventory/")
@login_required
def inventory():
    user = get_user_by_user_id(session.get('user_id'))
    steam_id = session.get('steam_id')
    inventory = parse_and_sort_inventory(fetch_inventory(steam_id))
    return render_template('inventory.html', steam_id=steam_id, inventory=inventory, user=user)

@app.route("/inventory/list", methods=['POST'])
@login_required
def list_item():
    seller_id = session.get("user_id")
    assetid = request.form.get('assetid', '')
    price = parse_price(request.form.get('price'))
    if price is None:
        return "Invalid price", 400

    # Item details come from Steam, never from the form
    inventory = parse_and_sort_inventory(fetch_inventory(session.get('steam_id')))
    if not inventory:
        return "Could not load your Steam inventory, try again", 502

    item = next((i for i in inventory if i['assetid'] == assetid), None)
    if not item or item['tradable'] != 1:
        return "Item is not a tradable item in your inventory", 400

    if is_listing(int(assetid), seller_id):
        return "Item already listed", 409

    asset_data = get_asset_data_by_name(item['market_name'])
    if not asset_data:
        return "Invalid item", 400

    insert_listing(seller_id, asset_data.id, int(assetid), price, item['icon_url'], item['inspect_link'])
    return redirect(url_for("inventory"))

@app.route("/my-listings/")
@login_required
def my_listings():
    user = get_user_by_user_id(session.get('user_id'))
    listings = build_listings_by_seller(user.id)
    return render_template("my-listings.html", user=user, listings=listings)

def listing_error(listing_id):
    """Why the logged-in user may not change this listing, or None."""
    listing = get_listing_by_id(listing_id)
    if not listing:
        return "Listing not found", 404
    if listing.seller_id != session.get('user_id'):
        return "This is not your listing", 403
    return None

@app.route("/my-listings/edit", methods=['POST'])
@login_required
def my_listings_edit():
    listing_id = request.form.get('listing_id', type=int)
    new_price = parse_price(request.form.get('new_price'))
    if listing_id is None or new_price is None:
        return "Invalid", 400

    error = listing_error(listing_id)
    if error:
        return error
    if not update_listing_price(listing_id, session.get('user_id'), new_price):
        return "Listing can no longer be edited", 409
    return redirect(url_for('my_listings'))

@app.route("/my-listings/delete", methods=['POST'])
@login_required
def my_listings_delete():
    listing_id = request.form.get('listing_id', type=int)
    if listing_id is None:
        return "Invalid", 400

    error = listing_error(listing_id)
    if error:
        return error
    if not remove_listing(listing_id, session.get('user_id')):
        return "Listing can no longer be deleted", 409
    return redirect(url_for('my_listings'))

@app.route("/my-sales")
@login_required
def my_sales():
    user = get_user_by_user_id(session.get('user_id'))
    sales = get_sales_by_user_id(user.id)  
    return render_template("my-sales.html", user=user, sales=sales)

@app.route("/my-purchases")
@login_required
def my_purchases():
    user = get_user_by_user_id(session.get('user_id'))
    purchases = get_purchases_by_user_id(user.id)
    return render_template("my-purchases.html", user=user, purchases=purchases)
### USER DASHBOARD SECTIONS END ###

### MARKET START ###
@app.route("/market")
def market():
    user = get_user_by_user_id(session.get('user_id'))
    assets = build_marketplace_data()
    return render_template('market.html', user=user, assets=assets)

@app.route("/market/item/<int:asset_id>/")
def market_item(asset_id):
    user = get_user_by_user_id(session.get('user_id'))
    asset_data = get_asset_data_by_id(asset_id)
    listings = get_listings_by_asset(asset_id)
    return render_template('market-item.html', asset=asset_data, listings=listings, user=user)
### MARKET END ###

### LOGIN START ###
def steam_return_url():
    return f"{BASE_URL}{url_for('after_login')}"

@app.route("/login")
def login():
    """Redirects users to Steam's OpenID login page"""
    steam_login_url = (
        f"{STEAM_OPENID_URL}?"
        "openid.ns=http://specs.openid.net/auth/2.0&"
        "openid.mode=checkid_setup&"
        f"openid.return_to={steam_return_url()}&"
        f"openid.realm={BASE_URL}/&"
        "openid.identity=http://specs.openid.net/auth/2.0/identifier_select&"
        "openid.claimed_id=http://specs.openid.net/auth/2.0/identifier_select"
    )
    return redirect(steam_login_url)

def verify_steam_login(args):
    """Returns the SteamID64 for a genuine Steam response addressed to this site, else None."""
    claimed_id = args.get("openid.claimed_id", "")
    match = CLAIMED_ID_PATTERN.fullmatch(claimed_id)
    signed = set(args.get("openid.signed", "").split(","))

    if not (match
            and args.get("openid.identity") == claimed_id
            and args.get("openid.mode") == "id_res"
            and args.get("openid.op_endpoint") == STEAM_OPENID_URL
            and args.get("openid.return_to") == steam_return_url()
            and {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce"} <= signed):
        return None

    openid_params = dict(args.items())
    openid_params["openid.mode"] = "check_authentication"
    try:
        response = requests.post(STEAM_OPENID_URL, data=openid_params, timeout=10)
    except requests.exceptions.RequestException as e:
        logging.error("Steam login check failed: %s", type(e).__name__)
        return None

    if "is_valid:true" not in response.text.split():
        return None
    if not use_nonce(args.get("openid.response_nonce", "")):
        return None
    return match.group(1)

def use_nonce(nonce):
    """Each Steam login response works once, and only shortly after Steam issued it."""
    try:
        issued = datetime.strptime(nonce[:20], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return False
    if abs(datetime.now(UTC) - issued) > timedelta(minutes=5):
        return False

    db.session.add(UsedNonce(digest=hashlib.sha256(nonce.encode()).hexdigest()))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    return True

@app.route("/after-login")
def after_login():
    steam_id = verify_steam_login(request.args)
    if not steam_id:
        return "Steam login validation failed", 400

    ### Checks if user is new or returning - If new, data is stored in DB ###
    if not is_user(steam_id):
        user_data = fetch_steam_info(steam_id)
        if not create_user(user_data):
            return "Could not fetch your Steam profile, try again", 502

    user = get_user_by_steam_id(steam_id)
    session.clear()
    session["steam_id"] = steam_id
    session["user_id"] = user.id
    update_last_login(user.id)

    return redirect(url_for("home"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))
### LOGIN END ###

@app.route('/settings')
@login_required
def settings():
    user = get_user_by_user_id(session.get('user_id'))
    return render_template('settings.html', user=user)

### ALL AJAX ROUTES / API ROUTES ##
@app.route("/api/me/save-settings", methods=['POST'])
def save_user_settings():
    if "user_id" not in session:
        return jsonify({"message": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}

    setting = data.get("setting")
    value = data.get("value")
    if not isinstance(setting, str) or not isinstance(value, str):
        return jsonify({"message": "Invalid request"}), 400
    value = value.strip()

    user_id = session.get("user_id")
    
    valid_settings = {"steam_api_key", "trade_link", "wallet_address"}
    if setting not in valid_settings:
        return jsonify({"message": "Invalid setting"}), 400

    if value and setting == "trade_link" and not validate_trade_url(value, session.get("steam_id"))[0]:
        return jsonify({"message": "That is not your Steam trade link"}), 400
    if value and setting == "wallet_address" and not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return jsonify({"message": "Invalid wallet address"}), 400

    if setting in {"steam_api_key", "trade_link"}:
        value = None if value == '' else encrypt(value)
    else:
        value = None if value == '' else value

    success = update_user_settings(user_id, setting, value)
    return jsonify({"message": "Success" if success else "Failed."}), 200 if success else 500

@app.route("/api/buy-listing", methods=['POST'])
@authorization_required
def buy_listing():
    buyer_id = session.get('user_id')
    data = request.get_json(silent=True) or {}

    try:
        listing_id = int(data.get('listing_id'))
    except (TypeError, ValueError):
        return jsonify(success=False, message="Invalid listing"), 400

    # Payments are simulated, so purchases are refused unless that is switched on
    if not payments.available():
        return jsonify(success=False, message="Checkout is not available yet"), 503

    listing = get_listing_by_id(listing_id)
    if not listing:
        return jsonify(success=False, message="Listing not found"), 404
    if listing.seller_id == buyer_id:
        return jsonify(success=False, message="You cannot buy your own listing"), 403
    if not get_user_by_user_id(buyer_id).trade_link:
        return jsonify(success=False, message="Save your trade link in Settings first"), 400

    result = purchase_listing(listing_id, buyer_id)
    if result == "unavailable":
        return jsonify(success=False, message="Listing is no longer available"), 409
    if result == "unpaid":
        return jsonify(success=False, message="Payment was not received"), 402

    return jsonify(success=True)

@app.route("/api/get-trade-payload/<int:transaction_id>", methods=['GET'])
@authorization_required
def get_trade_payload(transaction_id):
    transaction = owned_transaction(transaction_id)
    if not transaction:
        return jsonify(success=False, message="Unauthorized"), 403
    if transaction.status != 'AwaitingSellerAction':
        return jsonify(success=False, message="Trade is not waiting to be sent"), 409

    payload = build_trade_payload(transaction_id)
    if not payload:
        return jsonify(success=False, message="Buyer trade link not found"), 409

    return jsonify(success=True, payload=payload), 200

@app.route("/api/accept-trade/<int:transaction_id>", methods=['POST'])
@authorization_required
def accept_trade(transaction_id):
    if not owned_transaction(transaction_id):
        return jsonify(success=False, message="Unauthorized"), 403

    if not advance_transaction(transaction_id, 'PendingAcceptance', 'AwaitingSellerAction'):
        return jsonify(success=False, message="Trade cannot be accepted"), 409
    return jsonify(success=True), 200

@app.route("/api/send-trade-response", methods=['POST'])
@authorization_required
def send_trade_response():
    data = request.get_json(silent=True) or {}

    transaction_id = str(data.get("transaction_id", ""))
    trade_offer_id = str(data.get("trade_offer_id", ""))

    if data.get("status") != "success":
        return jsonify(success=False, error="Steam did not accept the trade offer"), 400

    if not re.fullmatch(r"\d{1,10}", transaction_id) or not re.fullmatch(r"\d{1,19}", trade_offer_id):
        return jsonify(success=False, error="Missing or invalid data"), 400

    if not owned_transaction(int(transaction_id)):
        return jsonify(success=False, error="Unauthorized"), 403

    # The offer itself is checked against Steam before the transaction is settled
    if not advance_transaction(int(transaction_id), 'AwaitingSellerAction', 'TradeSent',
                               trade_offer_id=int(trade_offer_id)):
        return jsonify(success=False, error="Trade cannot be marked as sent"), 409

    return jsonify(success=True), 200

@app.route("/api/me/get-pending-trades", methods=['GET'], strict_slashes=False)
@authorization_required
def get_pending_trades():
    user_id = session.get("user_id")
    trades = get_pending_trades_by_user(user_id)
    return jsonify(success=True, trades=trades)

@app.route("/api/me/process-matching-offers", methods=['POST'], strict_slashes=False)
@authorization_required
def process_matching_offers():
    """
    The client only says which offers may have changed. Their state is read from
    Steam with the seller's own Web API key.
    """
    offers = request.get_json(silent=True)

    if not isinstance(offers, list):
        return jsonify(success=False, error="Expected a list of offers"), 400

    seller = get_user_by_user_id(session.get('user_id'))
    if not seller.steam_api_key:
        return jsonify(success=False, error="Save your Steam API key in Settings to verify trades"), 409
    api_key = decrypt(seller.steam_api_key)

    offer_ids = {str(o.get("offer_id")) for o in offers if isinstance(o, dict)}

    for offer_id in offer_ids:
        if not re.fullmatch(r"\d{1,19}", offer_id):
            continue

        # Only this seller's transactions that are waiting on an offer
        transaction = get_sent_transaction(int(offer_id), seller.id)
        if not transaction:
            continue

        response = fetch_trade_info(api_key, offer_id)
        offer = ((response or {}).get("response") or {}).get("offer")
        buyer = get_user_by_user_id(transaction.buyer_id)
        listing = get_listing_by_id(transaction.listing_id)

        outcome = offer_outcome(offer, offer_id, buyer.steam_id, listing.assetid)
        if outcome:
            settle_transaction(transaction.id, outcome)

    return jsonify(success=True), 200

### DEVELOPERS ###
@app.route("/debug")
@developer_only
def debug():
    return dict(session)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=3000, debug=False)
