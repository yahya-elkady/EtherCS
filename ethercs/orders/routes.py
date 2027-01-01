import re

from flask import Blueprint, abort, jsonify, render_template, request, session, url_for

from ethercs.auth.decorators import authorization_required, login_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.escrow.payments import payments
from ethercs.escrow.routes import signature_for
from ethercs.listings.queries import get_listing_by_id
from ethercs.models import Case, Order
from ethercs.orders import limits, service
from ethercs.orders import machine as m
from ethercs.orders.queries import (
    build_trade_payload,
    extension_status,
    get_order_by_offer_id,
    get_pending_trades_by_user,
    get_purchases_by_user_id,
    get_sales_by_user_id,
    next_deadline,
    order_view,
    seller_gets,
    timeline,
)

bp = Blueprint('orders', __name__)


def owned_order(order_id):
    """The order, if the logged-in user is its seller."""
    order = service.get_order(order_id)
    if order and order.seller_id == session.get("user_id"):
        return order
    return None


@bp.route("/orders/<int:order_id>")
@login_required
def order_page(order_id):
    order = service.get_order(order_id)
    user_id = session.get("user_id")
    if not order or user_id not in (order.buyer_id, order.seller_id):
        abort(404)
    selling = order.seller_id == user_id
    return render_template("order.html", user=get_user_by_user_id(user_id), order=order_view(order, selling),
                           selling=selling, steps=timeline(order), deadline=next_deadline(order),
                           receives=seller_gets(order.amount, order.fee_bps),
                           on_chain=payments.on_chain(),
                           case=Case.query.filter_by(order_id=order_id).order_by(Case.id.desc()).first())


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

    too_much = limits.refusal(listing.price)
    if too_much:
        return jsonify(success=False, message=too_much), 409
    if payments.on_chain():
        seller = get_user_by_user_id(listing.seller_id)
        if not get_user_by_user_id(buyer_id).wallet_address:
            return jsonify(success=False, message="Link your wallet in Settings first"), 400
        if not signature_for(listing, seller):
            return jsonify(success=False, message="The seller has not signed this listing yet"), 409

    result, order_id = service.place_order(listing_id, buyer_id)
    if result == "unavailable":
        return jsonify(success=False, message="Listing is no longer available"), 409
    if result == "unpaid" and payments.on_chain():
        return jsonify(success=True, pay_url=url_for("orders.order_page", order_id=order_id))
    if result == "unpaid":
        return jsonify(success=False, message="Payment not received yet. The item is held for 15 minutes"), 402

    return jsonify(success=True)


@bp.route("/api/listing-order/<int:listing_id>")
@authorization_required
def listing_order(listing_id):
    """The buyer's live order for a listing, so a purchase that timed out is not tried again blind."""
    order = (Order.query.filter(Order.listing_id == listing_id, Order.buyer_id == session.get("user_id"),
                                Order.status.notin_((m.EXPIRED, m.REFUNDED)))
             .order_by(Order.id.desc()).first())
    return jsonify(success=True, order_id=order.id if order else None)


@bp.route("/api/get-trade-payload/<int:order_id>", methods=['GET'])
@authorization_required
def get_trade_payload(order_id):
    order = owned_order(order_id)
    if not order:
        return jsonify(success=False, message="Unauthorized"), 403
    if order.status != m.SELLER_ACCEPTED or order.trade_offer_id:
        return jsonify(success=False, message="Trade is not waiting to be sent"), 409

    payload = build_trade_payload(order_id)
    if not payload:
        return jsonify(success=False, message="Buyer trade link not found"), 409

    return jsonify(success=True, payload=payload), 200


@bp.route("/api/accept-trade/<int:order_id>", methods=['POST'])
@authorization_required
def accept_trade(order_id):
    if not owned_order(order_id):
        return jsonify(success=False, message="Unauthorized"), 403
    # Without it the delivery could never be verified
    if not get_user_by_user_id(session.get('user_id')).steam_api_key:
        return jsonify(success=False, message="Save your Steam API key in Settings first"), 409

    if not service.accept(order_id):
        return jsonify(success=False, message="This sale can no longer be accepted"), 409
    return jsonify(success=True), 200


def _record_offer(order_id, trade_offer_id):
    """The seller says which offer they sent. The order moves on only if Steam confirms it."""
    order_id, trade_offer_id = str(order_id), str(trade_offer_id)
    if not re.fullmatch(r"\d{1,10}", order_id) or not re.fullmatch(r"\d{1,19}", trade_offer_id):
        return jsonify(success=False, message="Missing or invalid data"), 400

    if not owned_order(int(order_id)):
        return jsonify(success=False, message="Unauthorized"), 403

    if not service.record_offer(int(order_id), int(trade_offer_id)):
        return jsonify(success=False, message="This sale is not waiting for an offer"), 409

    service.check_steam(int(order_id))
    return jsonify(success=True), 200


@bp.route("/api/send-trade-response", methods=['POST'])
@authorization_required
def send_trade_response():
    """From the My Sales page, for an offer sent by hand."""
    data = request.get_json(silent=True) or {}
    if data.get("status") != "success":
        return jsonify(success=False, message="Steam did not accept the trade offer"), 400
    return _record_offer(data.get("transaction_id", ""), data.get("trade_offer_id", ""))


@bp.route("/api/me/trade-sent", methods=['POST'])
@authorization_required
def trade_sent():
    """From the extension, right after it sent the offer."""
    data = request.get_json(silent=True) or {}
    return _record_offer(data.get("order_id", ""), data.get("trade_offer_id", ""))


@bp.route("/api/me/extension-status", methods=['GET'])
@authorization_required
def get_extension_status():
    return jsonify(success=True, **extension_status(session.get("user_id")))


@bp.route("/api/report-problem/<int:order_id>", methods=['POST'])
@authorization_required
def report_problem(order_id):
    order = service.get_order(order_id)
    if not order or order.buyer_id != session.get("user_id"):
        return jsonify(success=False, message="Unauthorized"), 403

    reason = (request.get_json(silent=True) or {}).get("reason")
    if reason not in service.PROBLEMS:
        return jsonify(success=False, message="Unknown reason"), 400
    if not service.report_problem(order_id, reason):
        return jsonify(success=False, message="This order is not in the protection period"), 409
    return jsonify(success=True), 200


@bp.route("/api/me/get-pending-trades", methods=['GET'], strict_slashes=False)
@authorization_required
def get_pending_trades():
    trades = get_pending_trades_by_user(session.get("user_id"))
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

    seller_id = session.get('user_id')
    if not get_user_by_user_id(seller_id).steam_api_key:
        return jsonify(success=False, error="Save your Steam API key in Settings to verify trades"), 409

    offer_ids = {str(o.get("offer_id")) for o in offers if isinstance(o, dict)}

    for offer_id in offer_ids:
        if not re.fullmatch(r"\d{1,19}", offer_id):
            continue

        order = get_order_by_offer_id(int(offer_id), seller_id)
        if order:
            service.advance(order.id)

    return jsonify(success=True), 200
