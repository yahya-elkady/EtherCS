"""
Work that happens on a timer, away from web requests: `flask worker`.

Simulated payment events (and later the contract's) belong here too.
"""
import logging
import time
from datetime import timedelta

from flask import current_app

from ethercs.auth.openid import NONCE_LIFETIME
from ethercs.cache import cache
from ethercs.catalog.importer import import_items, read_source
from ethercs.escrow import sync
from ethercs.models import Order, UsedNonce, db, utcnow
from ethercs.notifications import send_pending
from ethercs.orders import machine, service
from ethercs.trading import auctions, bargains


def advance_orders():
    """Deadlines, payments and trade checks for every open order."""
    ids = [row.id for row in db.session.query(Order.id).filter(Order.status.in_(machine.OPEN))]
    for order_id in ids:
        try:
            service.advance(order_id)
        except Exception:
            db.session.rollback()
            logging.exception("Could not advance order %s", order_id)


def purge_used_nonces():
    """An expired nonce is refused on its age, so it need not be kept."""
    cutoff = (utcnow() - NONCE_LIFETIME - timedelta(hours=1)).replace(tzinfo=None)
    UsedNonce.query.filter(UsedNonce.used_at < cutoff).delete()
    db.session.commit()


def refresh_catalogue():
    if current_app.config["CATALOG_REFRESH"] and cache().add("catalog:refreshed", "1", 24 * 3600):
        import_items(read_source())


JOBS = (auctions.settle, bargains.expire, sync.run, advance_orders, send_pending, purge_used_nonces,
        refresh_catalogue)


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
