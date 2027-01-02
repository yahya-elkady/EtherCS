"""
Brings orders and the contract into line, and checks they agree. The worker runs it; it holds
no position of its own, so restarting or repeating it is harmless.
"""
import logging

from flask import current_app

from ethercs.escrow import chain as c
from ethercs.escrow.payments import payments
from ethercs.models import ChainPayment, Flag, Order, User, db
from ethercs.notifications import notify
from ethercs.orders import machine as m
from ethercs.orders import service

HELD = (m.FUNDED, m.SELLER_ACCEPTED, m.OFFER_SENT, m.IN_PROTECTION, m.FROZEN)


def run():
    if current_app.config["PAYMENT_BACKEND"] != "chain":
        return
    rows = (db.session.query(Order.id, Order.status, Order.payment_reference)
            .join(ChainPayment, ChainPayment.reference == Order.payment_reference).all())
    problems = []
    chain = c.Chain()
    for order_id, status, reference in rows:
        try:
            problem = _one(chain, order_id, status, reference)
        except Exception as e:
            db.session.rollback()
            logging.error("Chain sync of order %s failed: %s", order_id, type(e).__name__)
            continue
        if problem:
            problems.append(f"order {order_id}: {problem}")

    held = chain.usdc.functions.balanceOf(chain.escrow.address).call()
    owed = chain.escrow.functions.totalOpen().call() + chain.escrow.functions.totalClaimable().call()
    if held < owed:
        problems.append(f"the contract holds {held} but owes {owed}")
    if problems:
        _raise_mismatch("; ".join(problems))


def _one(chain, order_id, status, reference):
    """Moves one order along. Returns what is wrong, if the two records cannot be reconciled."""
    state = chain.order(reference)[4]

    if status == m.AWAITING_PAYMENT:
        if not service.check_payment(order_id):
            if state == c.NONE:
                payments.submit(reference)  # the buyer may have closed the tab
    elif status in HELD:
        if state == c.REFUNDED:
            service.follow_chain(order_id, status, "refund")
        elif state == c.RELEASED:
            if not service.follow_chain(order_id, status, "release"):
                return f"paid out on chain while the order is {status}"
        elif state == c.NONE:
            return "the order is paid here but not on chain"
        elif status == m.IN_PROTECTION and state == c.FUNDED:
            chain.send(chain.escrow.functions.markDelivered(c._id(reference), bytes(32)))
    elif state in (c.FUNDED, c.DELIVERED):
        if status == m.RELEASED:
            return "released here but not on chain"
        payments.refund(reference)  # paid after it expired, or a refund that has not landed
    elif state == c.NONE and status in (m.RELEASED, m.REFUNDED):
        return f"{status} here but unknown on chain"
    return None


def _raise_mismatch(detail):
    """Stops new orders until a person clears it."""
    logging.error("Reconciliation failed: %s", detail)
    if db.session.get(Flag, c.MISMATCH):
        return
    db.session.add(Flag(name=c.MISMATCH, detail=detail[:500]))
    staff = {u.id for u in User.query.filter(User.role == "admin")} | current_app.config["DEVELOPER_IDS"]
    for user_id in staff:
        if db.session.get(User, user_id):
            notify(user_id, "Payments stopped: the contract and the database disagree", "/admin")
    db.session.commit()
