"""Offers, buy orders, saved searches, auctions, the seller shop and API keys."""
import hashlib
import secrets

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for

from ethercs.auth.decorators import login_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.cache import cache
from ethercs.catalog.queries import get_asset_data_by_id
from ethercs.errors import fail
from ethercs.listings import search
from ethercs.listings.prices import parse_price
from ethercs.models import ApiKey, Bargain, BuyOrder, Listing, SavedSearch, db
from ethercs.orders.queries import seller_record
from ethercs.support.standing import selling_problem
from ethercs.trading import auctions, bargains

bp = Blueprint('trading', __name__)

API_LIMIT_PER_MINUTE = 60
MAX_PER_USER = 50


def back(default="trading.trading"):
    target = request.form.get("next", "")
    return redirect(target if target.startswith("/") and not target.startswith(("//", "/\\")) else url_for(default))


def form_int(name):
    return request.form.get(name, type=int) or 0


@bp.route("/trading")
@login_required
def trading():
    user_id = session['user_id']
    sent = (db.session.query(Bargain, Listing).join(Listing, Listing.id == Bargain.listing_id)
            .filter(Bargain.buyer_id == user_id).order_by(Bargain.id.desc()).limit(50).all())
    received = (db.session.query(Bargain, Listing).join(Listing, Listing.id == Bargain.listing_id)
                .filter(Listing.seller_id == user_id, Bargain.status == "open").order_by(Bargain.id.desc()).all())
    orders = [(o, get_asset_data_by_id(o.asset_id)) for o in
              BuyOrder.query.filter(BuyOrder.user_id == user_id, BuyOrder.status != "cancelled")
              .order_by(BuyOrder.id.desc())]
    return render_template("trading.html", user=get_user_by_user_id(user_id), sent=sent, received=received,
                           buy_orders=orders, searches=SavedSearch.query.filter_by(user_id=user_id).all())


@bp.route("/offers", methods=['POST'])
@login_required
def make_offer():
    amount = parse_price(request.form.get("amount"))
    if amount is None:
        return fail("Invalid price", 400)
    problem = bargains.make(form_int("listing_id"), session['user_id'], amount)
    if problem:
        return fail(problem, 409)
    flash("Offer sent. It stands for 24 hours and nothing is paid unless the seller accepts")
    return back()


@bp.route("/offers/<int:offer_id>/<any(accept, decline, withdraw):action>", methods=['POST'])
@login_required
def answer_offer(offer_id, action):
    bargain = db.session.get(Bargain, offer_id) or abort(404)
    if action == "accept":
        problem = bargains.accept(bargain, session['user_id'])
        if problem:
            return fail(problem, 409)
        return redirect(url_for("orders.my_sales"))
    if not bargains.close(bargain, session['user_id'], action):
        return fail("That offer can no longer be changed", 409)
    return back()


@bp.route("/buy-orders", methods=['POST'])
@login_required
def create_buy_order():
    asset_id, price = form_int("asset_id"), parse_price(request.form.get("max_price"))
    limits = []
    for name in ("float_min", "float_max"):
        raw = (request.form.get(name) or "").strip()
        try:
            value = float(raw) if raw else None
        except ValueError:
            return fail("Float must be a number from 0 to 1", 400)
        if value is not None and not 0 <= value <= 1:
            return fail("Float must be a number from 0 to 1", 400)
        limits.append(value)
    if price is None or not get_asset_data_by_id(asset_id):
        return fail("Invalid price", 400)
    if BuyOrder.query.filter_by(user_id=session['user_id'], status="active").count() >= MAX_PER_USER:
        return fail("You have too many active buy orders", 409)
    if not get_user_by_user_id(session['user_id']).trade_link:
        return fail("Save your trade link in Settings first", 400)
    db.session.add(BuyOrder(user_id=session['user_id'], asset_id=asset_id, max_price=price,
                            float_min=limits[0], float_max=limits[1]))
    db.session.commit()
    flash("Buy order placed. It buys the next listing that fits")
    return back()


@bp.route("/buy-orders/<int:order_id>/cancel", methods=['POST'])
@login_required
def cancel_buy_order(order_id):
    buy_order = db.session.get(BuyOrder, order_id)
    if not buy_order or buy_order.user_id != session['user_id']:
        abort(404)
    buy_order.status = "cancelled"
    db.session.commit()
    return back()


@bp.route("/searches", methods=['POST'])
@login_required
def save_search():
    query_string = (request.form.get("query_string") or "")[:500]
    name = (request.form.get("name") or "").strip()[:60]
    if not query_string or not name:
        return fail("Give the search a name and at least one filter", 400)
    if SavedSearch.query.filter_by(user_id=session['user_id']).count() >= MAX_PER_USER:
        return fail("You have too many saved searches", 409)
    db.session.add(SavedSearch(user_id=session['user_id'], name=name, query_string=query_string))
    db.session.commit()
    flash("Search saved. You will be told about new matches")
    return back()


@bp.route("/searches/<int:search_id>/delete", methods=['POST'])
@login_required
def delete_search(search_id):
    saved = db.session.get(SavedSearch, search_id)
    if not saved or saved.user_id != session['user_id']:
        abort(404)
    db.session.delete(saved)
    db.session.commit()
    return back()


@bp.route("/auctions/start", methods=['POST'])
@login_required
def start_auction():
    problem = selling_problem(session['user_id'], adding=0)
    if problem:
        return fail(problem, 403)
    if not auctions.start(form_int("listing_id"), session['user_id'], form_int("hours")):
        return fail("That listing cannot be auctioned", 409)
    flash("Auction started at your asking price")
    return back("listings.my_listings")


@bp.route("/auctions/bid", methods=['POST'])
@login_required
def place_bid():
    amount = parse_price(request.form.get("amount"))
    if amount is None:
        return fail("Invalid price", 400)
    if not get_user_by_user_id(session['user_id']).trade_link:
        return fail("Save your trade link in Settings first", 400)
    problem = auctions.bid(form_int("listing_id"), session['user_id'], amount)
    if problem:
        return fail(problem, 409)
    flash("You are the highest bidder")
    return back()


@bp.route("/shop/<int:user_id>")
def shop(user_id):
    seller = get_user_by_user_id(user_id) or abort(404)
    listings = search.active_listings().filter(Listing.seller_id == user_id).order_by(Listing.price).all()
    return render_template("shop.html", user=get_user_by_user_id(session.get('user_id')), seller=seller,
                           listings=listings, record=seller_record(user_id))


# Public API: read only, with a key. Nothing here moves money.

def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


@bp.route("/api-keys", methods=['POST'])
@login_required
def create_api_key():
    ApiKey.query.filter_by(user_id=session['user_id']).delete()
    if request.form.get("revoke"):
        flash("API key revoked")
    else:
        key = f"ecs_{secrets.token_urlsafe(32)}"
        db.session.add(ApiKey(user_id=session['user_id'], key_hash=_hash(key), prefix=key[:8]))
        flash(f"Your new API key, shown only once: {key}")
    db.session.commit()
    return redirect(url_for("auth.settings"))


def _api_caller():
    """(error response, None) or (None, key row)."""
    sent = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    row = ApiKey.query.filter_by(key_hash=_hash(sent)).first() if sent else None
    if not row:
        return (jsonify(success=False, message="Send a valid key as: Authorization: Bearer <key>"), 401), None
    limit = current_app.config.get("API_LIMIT_PER_MINUTE", API_LIMIT_PER_MINUTE)
    if cache().count(f"api:{row.id}", 60) > limit:
        return (jsonify(success=False, message="Too many requests, try again in a minute"), 429), None
    return None, row


def _listing_json(listing):
    return {
        "id": listing.id, "item": listing.asset.name, "item_id": listing.asset_id, "price": str(listing.price),
        "float": listing.float_value, "paint_seed": listing.paint_seed, "wear": listing.wear,
        "stickers": [s.get("name") for s in listing.stickers or []],
        "auction_ends_at": listing.auction_ends_at.isoformat() + "Z" if listing.auction_ends_at else None,
    }


@bp.route("/api/v1/listings")
def api_listings():
    error, _ = _api_caller()
    if error:
        return error
    listings, total, page, pages = search.search(request.args)
    return jsonify(success=True, total=total, page=page, pages=pages,
                   listings=[_listing_json(x) for x in listings])


@bp.route("/api/v1/items/<int:asset_id>/sales")
def api_sales(asset_id):
    error, _ = _api_caller()
    if error:
        return error
    return jsonify(success=True, sales=[
        {"price": str(s.price), "float": s.float_value, "sold_at": s.sold_at.isoformat() + "Z"}
        for s in search.recent_sales(asset_id, 100)])
