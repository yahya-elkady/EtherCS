"""
Disputes. Opening one freezes the order; the evidence is collected for the staff member, who
can only pay the order's own seller or refund its own buyer, and must say why.
"""
from datetime import timedelta

from ethercs.models import Case, CaseNote, Order, OrderEvent, db, naive_now
from ethercs.notifications import notify
from ethercs.orders import machine as m
from ethercs.support.audit import log_action

DECIDE_WITHIN = timedelta(hours=72)


def evidence(order):
    """What the records say at the moment the case opens."""
    events = OrderEvent.query.filter_by(order_id=order.id).order_by(OrderEvent.id)
    return {
        "amount": str(order.amount), "status": order.status, "trade_offer_id": str(order.trade_offer_id or ""),
        "trade_id": order.trade_id or "", "received_assetid": str(order.received_assetid or ""),
        "delivered_at": order.delivered_at.isoformat() if order.delivered_at else "",
        "item_seen_in_buyer_inventory_at": order.item_seen_at.isoformat() if order.item_seen_at else "",
        "history": [f"{e.created_at:%Y-%m-%d %H:%M} {e.from_status or '-'} -> {e.to_status} [{e.actor}] {e.note}"
                    for e in events],
    }


def open_case(order_id, reason, opened_by=None):
    """The order's open case, creating it if needed. Does not commit."""
    case = Case.query.filter_by(order_id=order_id, status="open").first()
    if case:
        return case
    order = db.session.get(Order, order_id, populate_existing=True)
    case = Case(order_id=order_id, opened_by=opened_by, reason=reason[:500], evidence=evidence(order),
                due_at=naive_now() + DECIDE_WITHIN)
    db.session.add(case)
    for user_id in (order.buyer_id, order.seller_id):
        notify(user_id, f"A case was opened on order #{order_id}. It will be decided within 72 hours",
               f"/orders/{order_id}")
    return case


def add_note(case, author_id, text):
    db.session.add(CaseNote(case_id=case.id, author_id=author_id, text=text[:2000]))
    db.session.commit()


def decide(case, staff_id, move, reason):
    """None, or why not. `move` is 'release' or 'refund'."""
    from ethercs.orders import service

    order = service.get_order(case.order_id)
    if case.status != "open" or order.status != m.FROZEN:
        return "This case has nothing left to decide"
    if staff_id in (order.buyer_id, order.seller_id):
        return "You are part of this order; someone else must decide it"
    if move not in ("release", "refund") or not reason.strip():
        return "Choose release or refund and give the reason"
    case_id = case.id
    if not service.resolve(order.id, move, reason.strip()):
        return "The payment did not go through. Nothing was changed"
    case = db.session.get(Case, case_id)
    case.decided_by = staff_id
    case.decision, case.decision_reason = move, reason.strip()[:500]
    log_action(staff_id, f"case.{move}", f"order {order.id}", reason)
    db.session.commit()
    return None


def close_for(order_id, decision, reason):
    """The order was settled by any route, so its case is closed. Does not commit."""
    for case in Case.query.filter_by(order_id=order_id, status="open"):
        case.status, case.decided_at = "decided", naive_now()
        case.decision, case.decision_reason = decision, reason[:500]
