"""Notifications, cases, and the staff panel."""
import re

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ethercs.auth.decorators import login_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.crypto import encrypt
from ethercs.errors import fail
from ethercs.models import AdminLog, Case, CaseNote, Notification, Order, User, db, naive_now
from ethercs.notifications import send_email
from ethercs.orders import machine as m
from ethercs.orders import service
from ethercs.support import cases
from ethercs.support.audit import log_action
from ethercs.support.standing import strikes

bp = Blueprint('support', __name__)

EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,180}\.[^@\s]{2,}")
WEBHOOK = re.compile(r"https://(discord|discordapp)\.com/api/webhooks/\d+/[\w-]+")
ROLES = ("support", "admin")


def role_of(user_id):
    user = db.session.get(User, user_id) if user_id else None
    if not user:
        return None
    return "admin" if user.id in current_app.config["DEVELOPER_IDS"] else user.role


def staff_only(minimum="support"):
    """'support' lets both roles in; 'admin' only admins. Others are told the page does not exist."""
    role = role_of(session.get("user_id"))
    if role != "admin" and (minimum == "admin" or role != "support"):
        abort(404)
    return get_user_by_user_id(session["user_id"])


# Notifications

@bp.route("/notifications")
@login_required
def notifications():
    user_id = session['user_id']
    rows = Notification.query.filter_by(user_id=user_id).order_by(Notification.id.desc()).limit(50).all()
    unread = {n.id for n in rows if not n.is_read}
    Notification.query.filter_by(user_id=user_id, is_read=False).update({"is_read": True})
    db.session.commit()
    return render_template("notifications.html", user=get_user_by_user_id(user_id), rows=rows, unread=unread)


def _token():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="confirm-email")


@bp.route("/settings/alerts", methods=['POST'])
@login_required
def alert_settings():
    user = get_user_by_user_id(session['user_id'])
    email = (request.form.get("email") or "").strip()
    webhook = (request.form.get("discord_webhook") or "").strip()
    if email and not EMAIL.fullmatch(email):
        return fail("That is not an email address", 400)
    if webhook and not WEBHOOK.fullmatch(webhook):
        return fail("Use a webhook address from Discord", 400)

    if email != (user.email or ""):
        user.email, user.email_confirmed = email or None, False
        if email:
            link = current_app.config["BASE_URL"] + url_for("support.confirm_email",
                                                            token=_token().dumps([user.id, email]))
            try:
                sent = send_email(email, "Confirm your EtherCS alerts",
                                  f"Open this to get alerts at this address:\n{link}\n\nIgnore it if this was not you.")
            except OSError:
                sent = False
            flash("Check your email to confirm the address" if sent else "Saved, but email cannot be sent yet")
    if webhook:
        user.discord_webhook = encrypt(webhook)
    elif request.form.get("remove_discord"):
        user.discord_webhook = None
    db.session.commit()
    flash("Alert settings saved")
    return redirect(url_for("auth.settings"))


@bp.route("/confirm-email/<token>")
def confirm_email(token):
    try:
        user_id, email = _token().loads(token, max_age=24 * 3600)
    except (BadSignature, ValueError):
        return fail("That confirmation link is not valid any more", 400)
    user = db.session.get(User, user_id)
    if not user or user.email != email:
        return fail("That confirmation link is not valid any more", 400)
    user.email_confirmed = True
    db.session.commit()
    flash("Email confirmed")
    return redirect(url_for("listings.home"))


# Cases

def _order_party(order_id):
    order = db.session.get(Order, order_id)
    if not order or session.get("user_id") not in (order.buyer_id, order.seller_id):
        abort(404)
    return order


@bp.route("/orders/<int:order_id>/case", methods=['POST'])
@login_required
def open_case(order_id):
    order = _order_party(order_id)
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 10:
        return fail("Describe the problem in a sentence or two", 400)
    if order.status not in (*m.FREEZABLE, m.FROZEN):
        return fail("A case can only be opened while money is held", 409)

    case = Case.query.filter_by(order_id=order_id, status="open").first()
    if not case:
        case = cases.open_case(order_id, reason, opened_by=session["user_id"])
        db.session.commit()
    if order.status != m.FROZEN:
        service.freeze(order_id, "A case was opened", "system")
    cases.add_note(case, session["user_id"], reason)
    flash("Your case is open. The order is frozen until it is decided")
    return redirect(url_for("orders.order_page", order_id=order_id))


@bp.route("/cases/<int:case_id>/note", methods=['POST'])
@login_required
def case_note(case_id):
    case = db.session.get(Case, case_id) or abort(404)
    if not role_of(session["user_id"]):
        _order_party(case.order_id)
    text = (request.form.get("text") or "").strip()
    if not text or case.status != "open":
        return fail("Write something on an open case", 400)
    cases.add_note(case, session["user_id"], text)
    back = "support.admin_case" if request.form.get("staff") else None
    return redirect(url_for(back, case_id=case_id) if back else url_for("orders.order_page", order_id=case.order_id))


# Staff panel

@bp.route("/admin")
@login_required
def admin():
    user = staff_only()
    open_cases = Case.query.filter_by(status="open").order_by(Case.due_at).all()
    frozen = Order.query.filter_by(status=m.FROZEN).order_by(Order.frozen_at).all()
    return render_template("admin.html", user=user, cases=open_cases, frozen=frozen, now=naive_now(),
                           role=role_of(user.id),
                           log=AdminLog.query.order_by(AdminLog.id.desc()).limit(30).all())


@bp.route("/admin/cases/<int:case_id>")
@login_required
def admin_case(case_id):
    user = staff_only()
    case = db.session.get(Case, case_id) or abort(404)
    order = db.session.get(Order, case.order_id)
    notes = (db.session.query(CaseNote, User.display_name).join(User, User.id == CaseNote.author_id)
             .filter(CaseNote.case_id == case_id).order_by(CaseNote.id).all())
    return render_template("admin-case.html", user=user, case=case, order=order, notes=notes)


@bp.route("/admin/cases/<int:case_id>/decide", methods=['POST'])
@login_required
def decide(case_id):
    user = staff_only()
    case = db.session.get(Case, case_id) or abort(404)
    problem = cases.decide(case, user.id, request.form.get("move"), request.form.get("reason") or "")
    if problem:
        return fail(problem, 409)
    flash("Case decided")
    return redirect(url_for("support.admin"))


@bp.route("/admin/freeze", methods=['POST'])
@login_required
def freeze():
    user = staff_only()
    order_id = request.form.get("order_id", type=int)
    reason = (request.form.get("reason") or "").strip()
    order = db.session.get(Order, order_id) if order_id else None
    if not order or not reason or not service.freeze(order_id, reason):
        return fail("Give a reason and an order that is holding money", 409)
    cases.open_case(order_id, reason, opened_by=user.id)
    log_action(user.id, "order.freeze", f"order {order_id}", reason)
    db.session.commit()
    flash(f"Order #{order_id} is frozen")
    return redirect(url_for("support.admin"))


@bp.route("/admin/users/<int:user_id>")
@login_required
def admin_user(user_id):
    user = staff_only()
    subject = db.session.get(User, user_id) or abort(404)
    return render_template("admin-user.html", user=user, subject=subject, strikes=strikes(user_id),
                           role=role_of(user.id))


@bp.route("/admin/users/<int:user_id>", methods=['POST'])
@login_required
def change_user(user_id):
    user = staff_only("admin")
    subject = db.session.get(User, user_id) or abort(404)
    action, reason = request.form.get("action"), (request.form.get("reason") or "").strip()
    if not reason:
        return fail("Give the reason", 400)
    if action == "ban":
        subject.banned = True
    elif action == "unban":
        subject.banned = False
    elif action == "clear_strikes":
        subject.strikes_cleared_at = naive_now()
    elif action == "role" and request.form.get("role") in ("", *ROLES) and subject.id != user.id:
        subject.role = request.form.get("role") or None
    else:
        return fail("That action is not possible", 400)
    log_action(user.id, f"user.{action}", f"user {user_id}", f"{request.form.get('role', '')} {reason}".strip())
    db.session.commit()
    flash("Saved")
    return redirect(url_for("support.admin_user", user_id=user_id))
