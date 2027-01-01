from flask import Blueprint, redirect, render_template, request, session, url_for

from ethercs.auth.decorators import login_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.catalog.queries import get_asset_data_by_id, get_asset_data_by_name
from ethercs.listings.prices import parse_price
from ethercs.listings.queries import (
    build_listings_by_seller,
    build_marketplace_data,
    get_listing_by_id,
    get_listings_by_asset,
    insert_listing,
    is_listing,
    remove_listing,
    update_listing_price,
)
from ethercs.steam.client import fetch_inventory
from ethercs.steam.inventory import parse_and_sort_inventory

bp = Blueprint('listings', __name__)


@bp.route("/")
def home():
    user = get_user_by_user_id(session.get('user_id'))
    return render_template('home.html', user=user)


@bp.route("/inventory/")
@login_required
def inventory():
    user = get_user_by_user_id(session.get('user_id'))
    steam_id = session.get('steam_id')
    inventory = parse_and_sort_inventory(fetch_inventory(steam_id), steam_id)
    return render_template('inventory.html', steam_id=steam_id, inventory=inventory, user=user)


@bp.route("/inventory/list", methods=['POST'])
@login_required
def list_item():
    seller_id = session.get("user_id")
    assetid = request.form.get('assetid', '')
    price = parse_price(request.form.get('price'))
    if price is None:
        return "Invalid price", 400

    # Item details come from Steam, never from the form
    steam_id = session.get('steam_id')
    inventory = parse_and_sort_inventory(fetch_inventory(steam_id), steam_id)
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

    insert_listing(seller_id, asset_data.id, int(assetid), price, item['icon_url'], item['inspect_link'],
                   item['details'])
    return redirect(url_for("listings.inventory"))


@bp.route("/my-listings/")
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


@bp.route("/my-listings/edit", methods=['POST'])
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
    return redirect(url_for('listings.my_listings'))


@bp.route("/my-listings/delete", methods=['POST'])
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
    return redirect(url_for('listings.my_listings'))


@bp.route("/market")
def market():
    user = get_user_by_user_id(session.get('user_id'))
    assets = build_marketplace_data()
    return render_template('market.html', user=user, assets=assets)


@bp.route("/market/item/<int:asset_id>/")
def market_item(asset_id):
    user = get_user_by_user_id(session.get('user_id'))
    asset_data = get_asset_data_by_id(asset_id)
    listings = get_listings_by_asset(asset_id)
    return render_template('market-item.html', asset=asset_data, listings=listings, user=user)
