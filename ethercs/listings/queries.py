import logging

from ethercs.models import Listing, db


def insert_listing(seller_id, asset_id, assetid, price, icon_url, inspect_link, details=None):

    new_listing = Listing(
        seller_id = seller_id,
        asset_id = asset_id,
        assetid = assetid,
        price = price,
        icon_url = icon_url,
        inspect_link = inspect_link,
        **(details or {})
    )
    db.session.add(new_listing)
    db.session.commit()
    logging.info(f"New listing added by UserID: {seller_id}")
    return True


def _update_active_listing(listing_id, seller_id, values):
    """Changes a listing only if it belongs to the seller and is still Active."""
    changed = (Listing
               .query
               .filter_by(id=listing_id, seller_id=seller_id, status='Active')
               .update(values))
    db.session.commit()
    return changed == 1


def remove_listing(listing_id, seller_id):
    # Marked as Removed, not deleted, because transactions may reference it
    removed = _update_active_listing(listing_id, seller_id, {'status': 'Removed'})
    if removed:
        logging.info(f"Removed ListingID: {listing_id}")
    return removed


def update_listing_price(listing_id, seller_id, new_price):
    updated = _update_active_listing(listing_id, seller_id, {'price': new_price})
    if updated:
        logging.info(f"ListingID: {listing_id} - Price changed to ${new_price}")
    return updated


def is_listing(assetid, seller_id):
    listing = (Listing
               .query
               .filter(Listing.assetid == assetid, Listing.seller_id == seller_id)
               .filter(Listing.status != 'Removed')
               .filter(Listing.status != 'Sold')
               .first())
    return bool(listing)


def get_listing_by_id(listing_id):
    return (Listing
            .query
            .filter_by(id=listing_id)
            .first())


def build_listings_by_seller(seller_id):
    if not seller_id:
        return None

    listings = (Listing
                .query
                .filter_by(
                    seller_id=seller_id,
                    status='Active'
                           )
                .all())

    if listings:
        return [
            {
                'id': listing.id,
                'seller_id': listing.seller_id,
                'price': listing.price,
                'icon_url': listing.icon_url,
                'inspect_link': listing.inspect_link,
                'market_name': listing.asset.name,
                'weapon_type': listing.asset.weapon_type,
                'exterior': listing.asset.exterior,
                'float_value': listing.float_value,
            }
            for listing in listings
        ]
    return None
