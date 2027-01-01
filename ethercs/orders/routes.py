import re

from flask import Blueprint, jsonify, render_template, request, session

from ethercs.auth.decorators import authorization_required, login_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.crypto import decrypt
from ethercs.escrow.payments import payments
from ethercs.listings.queries import get_listing_by_id
from ethercs.orders.offers import check_sent_transaction
from ethercs.orders.queries import (
    advance_transaction,
    build_trade_payload,
    get_pending_trades_by_user,
    get_purchases_by_user_id,
    get_sales_by_user_id,
    get_sent_transaction,
    get_transaction_by_id,
    purchase_listing,
)

bp = Blueprint('orders', __name__)


def owned_transaction(transaction_id):
    """The transaction, if the logged-in user is its seller."""
    transaction = get_transaction_by_id(transaction_id)
    if transaction and transaction.seller_id == session.get("user_id"):
        return transaction
    return None


@bp.route("/my-sales")
@login_required
def my_sales():
    user = get_user_by_user_id(session.get('user_id'))
    sales = get_sales_by_user_id(user.id)
    return render_template("my-sales.html", user=user, sales=sales)


@bp.route("/my-purchases")
@login_required
def my_purchases():
    user = get_user_by_user_id(session.get('user_id'))
    purchases = get_purchases_by_user_id(user.id)
    return render_template("my-purchases.html", user=user, purchases=purchases)


@bp.route("/api/buy-listing", methods=['POST'])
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


@bp.route("/api/get-trade-payload/<int:transaction_id>", methods=['GET'])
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


@bp.route("/api/accept-trade/<int:transaction_id>", methods=['POST'])
@authorization_required
def accept_trade(transaction_id):
    if not owned_transaction(transaction_id):
        return jsonify(success=False, message="Unauthorized"), 403

    if not advance_transaction(transaction_id, 'PendingAcceptance', 'AwaitingSellerAction'):
        return jsonify(success=False, message="Trade cannot be accepted"), 409
    return jsonify(success=True), 200


@bp.route("/api/send-trade-response", methods=['POST'])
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


@bp.route("/api/me/get-pending-trades", methods=['GET'], strict_slashes=False)
@authorization_required
def get_pending_trades():
    user_id = session.get("user_id")
    trades = get_pending_trades_by_user(user_id)
    return jsonify(success=True, trades=trades)


@bp.route("/api/me/process-matching-offers", methods=['POST'], strict_slashes=False)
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

        check_sent_transaction(transaction, api_key)

    return jsonify(success=True), 200
