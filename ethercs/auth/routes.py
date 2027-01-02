import re

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from ethercs.auth.decorators import login_required
from ethercs.auth.openid import login_url, verify_steam_login
from ethercs.auth.queries import (
    create_user,
    get_user_by_steam_id,
    get_user_by_user_id,
    is_user,
    update_last_login,
    update_user_settings,
)
from ethercs.crypto import decrypt, encrypt
from ethercs.errors import fail
from ethercs.models import naive_now
from ethercs.notifications import notify
from ethercs.steam.client import fetch_steam_info
from ethercs.steam.inventory import validate_trade_url

bp = Blueprint('auth', __name__)


@bp.route("/login")
def login():
    """Redirects users to Steam's OpenID login page"""
    return redirect(login_url())


@bp.route("/after-login")
def after_login():
    steam_id = verify_steam_login(request.args)
    if not steam_id:
        return fail("Steam login validation failed", 400)

    ### Checks if user is new or returning - If new, data is stored in DB ###
    if not is_user(steam_id):
        user_data = fetch_steam_info(steam_id)
        if not create_user(user_data):
            return fail("Could not fetch your Steam profile, try again", 502)

    user = get_user_by_steam_id(steam_id)
    session.clear()
    session["steam_id"] = steam_id
    session["user_id"] = user.id
    update_last_login(user.id)

    return redirect(url_for("listings.home"))


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("listings.home"))


@bp.route('/settings')
@login_required
def settings():
    user = get_user_by_user_id(session.get('user_id'))
    # The key is never sent back to the page; only whether one is saved
    trade_link = decrypt(user.trade_link) if user.trade_link else ""
    return render_template('settings.html', user=user, trade_link=trade_link, has_key=bool(user.steam_api_key))


@bp.route("/api/me/save-settings", methods=['POST'])
def save_user_settings():
    if "user_id" not in session:
        return jsonify({"message": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}

    setting = data.get("setting")
    value = data.get("value")
    if not isinstance(setting, str) or not isinstance(value, str):
        return jsonify({"message": "Invalid request"}), 400
    value = value.strip()

    user_id = session.get("user_id")

    valid_settings = {"steam_api_key", "trade_link", "wallet_address"}
    if setting not in valid_settings:
        return jsonify({"message": "Invalid setting"}), 400

    if value and setting == "trade_link" and not validate_trade_url(value, session.get("steam_id"))[0]:
        return jsonify({"message": "That is not your Steam trade link"}), 400
    if value and setting == "wallet_address" and not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return jsonify({"message": "Invalid wallet address"}), 400

    if setting in {"steam_api_key", "trade_link"}:
        value = None if value == '' else encrypt(value)
    else:
        value = None if value == '' else value

    if setting == "wallet_address":
        user = get_user_by_user_id(user_id)
        if value and value != user.wallet_address:
            user.wallet_changed_at = naive_now()
            notify(user_id, "Your payout wallet was changed. Payouts wait 72 hours. Not you? Open a case",
                   "/settings")
    success = update_user_settings(user_id, setting, value)
    return jsonify({"message": "Success" if success else "Failed."}), 200 if success else 500
