"""
Work that happens on a timer, away from web requests: `flask worker`.

Simulated payment events (and later the contract's) belong here too.
"""
import logging
import time
from datetime import timedelta

from ethercs.auth.openid import NONCE_LIFETIME
from ethercs.auth.queries import get_user_by_user_id
from ethercs.cache import cache
from ethercs.crypto import decrypt
from ethercs.models import Transaction, UsedNonce, db, utcnow
from ethercs.orders.offers import check_sent_transaction


def verify_sent_trades():
    """Settles finished offers even when no browser extension reports them."""
    for transaction in Transaction.query.filter_by(status="TradeSent").all():
        seller = get_user_by_user_id(transaction.seller_id)
        if not seller.steam_api_key or not transaction.trade_offer_id:
            continue
        check_sent_transaction(transaction, decrypt(seller.steam_api_key))


def purge_used_nonces():
    """An expired nonce is refused on its age, so it need not be kept."""
    cutoff = (utcnow() - NONCE_LIFETIME - timedelta(hours=1)).replace(tzinfo=None)
    UsedNonce.query.filter(UsedNonce.used_at < cutoff).delete()
    db.session.commit()


JOBS = (verify_sent_trades, purge_used_nonces)


def run_once():
    """Runs each job. One failing job does not stop the others."""
    for job in JOBS:
        try:
            job()
        except Exception:
            db.session.rollback()
            logging.exception("Worker job %s failed", job.__name__)


def run_forever(interval):
    logging.info("Worker started, every %s seconds", interval)
    while True:
        # With several workers, only one runs each round
        if cache().add("worker:lock", "1", interval - 1):
            run_once()
        db.session.remove()
        time.sleep(interval)
