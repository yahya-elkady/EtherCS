import logging

from sqlalchemy.exc import IntegrityError

from ethercs.crypto import decrypt
from ethercs.escrow.payments import payments
from ethercs.listings.queries import get_listing_by_id
from ethercs.models import Asset, Listing, Transaction, User, db
from ethercs.steam.inventory import parse_trade_link


def purchase_listing(listing_id, buyer_id):
    """
    Locks an Active listing, takes the payment and records the transaction in one commit.
    Returns 'ok', 'unavailable' or 'unpaid'.
    """
    # The conditional update lets only one of two simultaneous buyers succeed
    locked = (Listing
              .query
              .filter(Listing.id == listing_id,
                      Listing.status == 'Active',
                      Listing.seller_id != buyer_id)
              .update({'status': 'Locked'}))
    if locked != 1:
        db.session.rollback()
        return "unavailable"

    listing = get_listing_by_id(listing_id)
    reference = payments.start(buyer_id, listing.seller_id, listing.price)
    if not payments.confirm(reference):
        db.session.rollback()
        return "unpaid"

    db.session.add(Transaction(
        buyer_id=buyer_id,
        seller_id=listing.seller_id,
        listing_id=listing_id,
        amount=listing.price,
        transaction_hash=reference,
    ))
    db.session.commit()
    logging.info(f"New transaction initiated between BuyerID: {buyer_id} & SellerID: {listing.seller_id}")
    return "ok"


def get_transaction_by_id(transaction_id):
    return (Transaction
            .query
            .filter_by(id=transaction_id)
            .first())


def advance_transaction(transaction_id, from_status, to_status, **values):
    """Moves a transaction to the next status only from the expected one."""
    try:
        changed = (Transaction
                   .query
                   .filter_by(id=transaction_id, status=from_status)
                   .update({'status': to_status, **values}))
        db.session.commit()
    except IntegrityError: # trade_offer_id already used by another transaction
        db.session.rollback()
        return False

    if changed == 1:
        logging.info(f"TransactionID: {transaction_id} - Status changed from {from_status} to {to_status}")
    return changed == 1


def settle_transaction(transaction_id, outcome):
    """Closes a sent trade as 'Success' or 'Failed' and updates its listing."""
    changed = (Transaction
               .query
               .filter_by(id=transaction_id, status='TradeSent')
               .update({'status': outcome}))
    if changed != 1:
        db.session.rollback()
        return False

    transaction = get_transaction_by_id(transaction_id)
    move = payments.release if outcome == 'Success' else payments.refund
    if not move(transaction.transaction_hash):
        # Sales made before payments were recorded have nothing to move
        logging.warning(f"TransactionID: {transaction_id} - No held payment to settle")

    listing_status = 'Sold' if outcome == 'Success' else 'Active'
    (Listing
     .query
     .filter_by(id=transaction.listing_id)
     .update({'status': listing_status}))
    db.session.commit()
    logging.info(f"TransactionID: {transaction_id} - Settled as {outcome}")
    return True


def get_sales_by_user_id(user_id):
    sales = (
        db.session.query(
            Transaction.id.label('transaction_id'),
            Transaction.amount,
            Transaction.status,
            Transaction.created_at,
            Listing.icon_url,
            Listing.inspect_link,
            Asset.name.label('market_name'),
            User.display_name.label('buyer_name'),
            User.profile_url.label('buyer_profile'),
            User.trade_link.label('buyer_trade_link')
        )
        .join(Listing, Transaction.listing_id == Listing.id)
        .join(Asset, Listing.asset_id == Asset.id)
        .join(User, Transaction.buyer_id == User.id)
        .filter(Transaction.seller_id == user_id)
        .order_by(Transaction.created_at.desc())
        .all()
    )

    return [
        {
            'transaction_id': t.transaction_id,
            'amount': t.amount,
            'status': t.status,
            'created_at': t.created_at,
            'icon_url': t.icon_url,
            'inspect_link': t.inspect_link,
            'market_name': t.market_name,
            'buyer_name': t.buyer_name,
            'buyer_profile': t.buyer_profile,
            'buyer_trade_link': decrypt(t.buyer_trade_link) if t.status == 'Pending' else None
        }
        for t in sales
    ]


def get_purchases_by_user_id(user_id):

    purchases = (
        db.session.query(
            Transaction.id.label('transaction_id'),
            Transaction.amount,
            Transaction.status,
            Transaction.created_at,
            Listing.icon_url,
            Listing.inspect_link,
            Asset.name.label('market_name'),
            User.display_name.label('seller_name'),
            User.profile_url.label('seller_profile'),
            Transaction.trade_offer_id
        )
        .join(Listing, Transaction.listing_id == Listing.id)
        .join(Asset, Listing.asset_id == Asset.id)
        .join(User, Transaction.seller_id == User.id)
        .filter(Transaction.buyer_id == user_id)
        .order_by(Transaction.created_at.desc())
        .all()
    )

    return [
        {
            'transaction_id': t.transaction_id,
            'amount': t.amount,
            'status': t.status,
            'created_at': t.created_at,
            'icon_url': t.icon_url,
            'inspect_link': t.inspect_link,
            'market_name': t.market_name,
            'seller_name': t.seller_name,
            'seller_profile': t.seller_profile,
            'trade_offer_id': t.trade_offer_id
        }
        for t in purchases
    ]


def get_pending_trades_by_user(user_id):
    trades = (
        Transaction.query
        .filter_by(seller_id=user_id)
        .filter(Transaction.status == 'TradeSent')
        .all()
    )
    return [{'offer_id': trade.trade_offer_id} for trade in trades]


def get_sent_transaction(offer_id, seller_id):
    return (Transaction
            .query
            .filter_by(trade_offer_id=offer_id, seller_id=seller_id, status='TradeSent')
            .first())


def build_trade_payload(transaction_id):
    payload = (
        db.session.query(
            Listing.assetid,
            User.steam_id,
            User.trade_link,
            Transaction.id.label('transaction_id'),
        )
        .join(Transaction, Transaction.listing_id == Listing.id)
        .join(User, User.id == Transaction.buyer_id)
        .filter(Transaction.id == transaction_id)
        .first()
    )

    if not payload or not payload.trade_link:
        return None

    partner_id, trade_token = parse_trade_link(decrypt(payload.trade_link))

    return {
        "item_assetid": str(payload.assetid),
        "buyer_steam_id": str(payload.steam_id),
        "buyer_partner_id": str(partner_id),
        "buyer_trade_token": trade_token,
        "message": f"EtherCS - Transaction #{payload.transaction_id}"
    }
