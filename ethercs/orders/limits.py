"""
The launch gates' caps: how big one order may be, and how much may be held in total.
0 means no cap. Production starts at the invite-only beta's numbers.
"""
from decimal import Decimal

from flask import current_app
from sqlalchemy import func

from ethercs.models import Bid, Order, db
from ethercs.orders import machine as m


def held():
    """Everything in open orders, including ones still being paid, and leading bids."""
    def total(column, condition):
        return Decimal(db.session.query(func.coalesce(func.sum(column), 0)).filter(condition).scalar())
    return total(Order.amount, Order.status.in_(m.OPEN)) + total(Bid.amount, Bid.state == "leading")


def refusal(amount):
    """Why a new payment of this size may not start, or None."""
    per_order, in_total = current_app.config["ORDER_LIMIT"], current_app.config["HELD_LIMIT"]
    if per_order and amount > per_order:
        return f"For now, one order can be at most ${per_order}"
    if in_total and held() + amount > in_total:
        return "We are holding as much as we allow for now. Try again once some orders finish"
    return None
