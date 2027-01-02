from decimal import Decimal

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ethercs.auth.decorators import login_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.catalog.queries import get_asset_data_by_id, get_asset_data_by_name
from ethercs.errors import fail
from ethercs.escrow.payments import payments
from ethercs.escrow.routes import signature_for
from ethercs.listings import search
from ethercs.listings.prices import parse_price, suggested_price
from ethercs.listings.queries import (
    build_listings_by_seller,
    get_listing_by_id,
    insert_listing,
    is_listing,
    remove_listing,
    update_listing_price,
)
from ethercs.models import Bid, Listing, Watch, db
from ethercs.orders.queries import escrow_totals, seller_gets, seller_record
from ethercs.steam.client import fetch_inventory
from ethercs.steam.inventory import parse_and_sort_inventory
from ethercs.support.standing import selling_problem
from ethercs.trading import alerts, auctions

bp = Blueprint('listings', __name__)


CART_LIMIT = 20


def current_user():
    return get_user_by_user_id(session.get('user_id'))


def back(default):
    """The local page a form came from."""
    target = request.form.get("next", "")
    return redirect(target if target.startswith("/") and not target.startswith(("//", "/\\")) else url_for(default))


@bp.route("/")
def home():
    newest = search.active_listings().order_by(Listing.created_at.desc(), Listing.id.desc()).limit(8).all()
    return render_template('home.html', user=current_user(), totals=escrow_totals(), newest=newest)


@bp.route("/inventory/")
@login_required
def inventory():
    steam_id = session.get('steam_id')
    raw = fetch_inventory(steam_id)
    items = parse_and_sort_inventory(raw, steam_id) or []

    listed = {row.assetid for row in db.session.query(Listing.assetid).filter(
        Listing.seller_id == session.get('user_id'), Listing.status.in_(("Active", "Locked")))}
    suggestions = {}
    for item in items:
        item["listed"] = int(item["assetid"]) in listed
        name = item["market_name"]
        if name not in suggestions:
            asset = get_asset_data_by_name(name)
            suggestions[name] = (asset, *suggested_price(asset.id)) if asset else (None, None, None)
        asset, item["suggested"], item["suggested_from"] = suggestions[name]
        item["sellable"] = bool(asset) and item["tradable"] == 1 and not item["listed"]

    return render_template('inventory.html', user=current_user(), items=items, failed=raw is None,
                           fee_bps=current_app.config["FEE_BPS"])


@bp.route("/inventory/list", methods=['POST'])
@login_required
def list_item():
    """Lists one item, or every ticked one. Nothing is listed unless all of them are valid."""
    seller_id = session.get("user_id")
    assetids = request.form.getlist('assetid')[:100]
    if not assetids:
        return fail("Pick at least one item", 400)
    prices = {a: parse_price(request.form.get(f'price_{a}') or request.form.get('price')) for a in assetids}
    if None in prices.values():
        return fail("Invalid price", 400)
    problem = selling_problem(seller_id, adding=len(prices))
    if problem:
        return fail(problem, 403)

    # Item details come from Steam, never from the form
    steam_id = session.get('steam_id')
    inventory = parse_and_sort_inventory(fetch_inventory(steam_id), steam_id)
    if not inventory:
        return fail("Could not load your Steam inventory, try again", 502)
    owned = {i['assetid']: i for i in inventory}

    ready = []
    for assetid in dict.fromkeys(assetids):
        item = owned.get(assetid)
        if not item or item['tradable'] != 1:
            return fail("That is not a tradable item in your inventory", 400)
        if is_listing(int(assetid), seller_id):
            return fail("Item already listed", 409)
        asset = get_asset_data_by_name(item['market_name'])
        if not asset:
            return fail(f"Invalid item: {item['market_name']} is not in the catalogue", 400)
        ready.append((asset.id, int(assetid), prices[assetid], item))

    for asset_id, assetid, price, item in ready:
        alerts.on_listed(insert_listing(seller_id, asset_id, assetid, price, item['icon_url'],
                                        item['inspect_link'], item['details']))
    flash(f"Listed {len(ready)} item{'s' if len(ready) != 1 else ''}")
    return redirect(url_for("listings.inventory"))


@bp.route("/my-listings/")
@login_required
def my_listings():
    user = get_user_by_user_id(session.get('user_id'))
    listings = build_listings_by_seller(user.id)
    on_chain = payments.on_chain()
    for listing in listings or []:
        listing['unsigned'] = on_chain and not signature_for(get_listing_by_id(listing['id']), user)
    return render_template("my-listings.html", user=user, listings=listings, on_chain=on_chain)


def listing_error(listing_id):
    """Why the logged-in user may not change this listing, or None."""
    listing = get_listing_by_id(listing_id)
    if not listing:
        return "Listing not found", 404
    if listing.seller_id != session.get('user_id'):
        return "This is not your listing", 403
    return None


@bp.route("/my-listings/edit", methods=['POST'])
@login_required
def my_listings_edit():
    listing_id = request.form.get('listing_id', type=int)
    new_price = parse_price(request.form.get('new_price'))
    if listing_id is None or new_price is None:
        return fail("Invalid request", 400)

    error = listing_error(listing_id)
    if error:
        return fail(*error)
    if not update_listing_price(listing_id, session.get('user_id'), new_price):
        return fail("Listing can no longer be edited", 409)
    alerts.on_listed(listing_id)
    return redirect(url_for('listings.my_listings'))


@bp.route("/my-listings/delete", methods=['POST'])
@login_required
def my_listings_delete():
    listing_id = request.form.get('listing_id', type=int)
    if listing_id is None:
        return fail("Invalid request", 400)

    error = listing_error(listing_id)
    if error:
        return fail(*error)
    if not remove_listing(listing_id, session.get('user_id')):
        return fail("Listing can no longer be deleted", 409)
    return redirect(url_for('listings.my_listings'))


@bp.route("/my-listings/bulk", methods=['POST'])
@login_required
def my_listings_bulk():
    """Moves the price of every ticked listing by a percentage."""
    percent = request.form.get('percent', type=int)
    ids = request.form.getlist('listing_id', type=int)[:100]
    if not ids or percent is None or not -90 <= percent <= 500:
        return fail("Tick some listings and give a change from -90 to 500 percent", 400)

    changed = 0
    for listing_id in ids:
        listing = get_listing_by_id(listing_id)
        if not listing or listing.seller_id != session['user_id']:
            return fail("This is not your listing", 403)
        price = parse_price(str((listing.price * (100 + percent) / 100).quantize(Decimal("0.01"))))
        if price and update_listing_price(listing_id, session['user_id'], price):
            changed += 1
            alerts.on_listed(listing_id)
    flash(f"Changed {changed} price{'s' if changed != 1 else ''}")
    return redirect(url_for('listings.my_listings'))


@bp.route("/market")
def market():
    listings, total, page, pages = search.search(request.args)
    # What is actually filtering: an empty form field and the sort order are not
    filters = {name: [v for v in values if v] for name, values in request.args.to_dict(flat=False).items()
               if name != "page" and any(values)}
    if filters.get("sort") == ["price_asc"]:
        del filters["sort"]
    return render_template('market.html', user=current_user(), listings=listings, total=total, page=page,
                           pages=pages, filters=filters, choices=search.filter_choices(),
                           wears=search.WEARS, sorts=search.SORTS)


@bp.route("/market/item/<int:asset_id>/")
def market_item(asset_id):
    asset = get_asset_data_by_id(asset_id)
    if not asset:
        abort(404)
    listings = search.active_listings().filter(Listing.asset_id == asset_id).order_by(Listing.price).all()
    sales = search.recent_sales(asset_id)
    watch = Watch.query.filter_by(user_id=session.get('user_id'), asset_id=asset_id).first()
    return render_template('market-item.html', user=current_user(), asset=asset, listings=listings,
                           sales=sales, chart=search.chart(sales), watch=watch)


@bp.route("/listing/<int:listing_id>")
def listing_page(listing_id):
    listing = get_listing_by_id(listing_id)
    if not listing or listing.status == "Removed":
        abort(404)
    sales = search.recent_sales(listing.asset_id)
    watch = Watch.query.filter_by(user_id=session.get('user_id'), asset_id=listing.asset_id).first()
    seller = get_user_by_user_id(listing.seller_id)
    return render_template('listing.html', user=current_user(), listing=listing, seller=seller,
                           record=seller_record(seller.id), sales=sales, chart=search.chart(sales),
                           similar=search.similar_listings(listing), watch=watch,
                           bids=Bid.query.filter_by(listing_id=listing.id).order_by(Bid.id.desc()).limit(5).all(),
                           minimum_bid=auctions.minimum_bid(listing) if listing.auction_ends_at else None,
                           in_cart=listing.id in session.get("cart", []),
                           receives=seller_gets(listing.price, current_app.config["FEE_BPS"]))


@bp.route("/cart")
def cart():
    ids = session.get("cart", [])
    listings = search.active_listings().filter(Listing.id.in_(ids)).all() if ids else []
    gone = len(ids) - len(listings)
    session["cart"] = [listing.id for listing in listings]
    return render_template('cart.html', user=current_user(), listings=listings, gone=gone,
                           total=sum((listing.price for listing in listings), 0))


@bp.route("/cart/add", methods=['POST'])
def cart_add():
    listing_id = request.form.get("listing_id", type=int)
    listing = get_listing_by_id(listing_id) if listing_id else None
    if not listing or listing.status != "Active" or listing.seller_id == session.get("user_id"):
        return fail("That listing cannot be added to your cart", 409)
    items = session.get("cart", [])
    if listing_id not in items:
        session["cart"] = [*items, listing_id][-CART_LIMIT:]
    flash("Added to your cart")
    return back("listings.cart")


@bp.route("/cart/remove", methods=['POST'])
def cart_remove():
    session["cart"] = [i for i in session.get("cart", []) if i != request.form.get("listing_id", type=int)]
    return back("listings.cart")


@bp.route("/watchlist")
@login_required
def watchlist():
    watches = Watch.query.filter_by(user_id=session['user_id']).order_by(Watch.id.desc()).all()
    rows = []
    for watch in watches:
        cheapest = (search.active_listings().filter(Listing.asset_id == watch.asset_id)
                    .order_by(Listing.price).first())
        rows.append((watch, get_asset_data_by_id(watch.asset_id), cheapest))
    return render_template('watchlist.html', user=current_user(), rows=rows)


@bp.route("/watch", methods=['POST'])
@login_required
def watch_item():
    asset_id = request.form.get("asset_id", type=int)
    raw = (request.form.get("max_price") or "").strip()
    max_price = parse_price(raw) if raw else None
    if not asset_id or not get_asset_data_by_id(asset_id) or (raw and max_price is None):
        return fail("Invalid request", 400)
    watch = Watch.query.filter_by(user_id=session['user_id'], asset_id=asset_id).first()
    if request.form.get("remove"):
        if watch:
            db.session.delete(watch)
            flash("Removed from your watchlist")
    else:
        if not watch:
            watch = Watch(user_id=session['user_id'], asset_id=asset_id)
            db.session.add(watch)
        watch.max_price = max_price
        flash("Saved to your watchlist")
    db.session.commit()
    return back("listings.watchlist")
