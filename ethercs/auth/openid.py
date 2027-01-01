"""Steam's OpenID login."""
import hashlib
import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import requests
from flask import current_app, url_for
from sqlalchemy.exc import IntegrityError

from ethercs.models import UsedNonce, db

STEAM_OPENID_URL = "https://steamcommunity.com/openid/login"
CLAIMED_ID_PATTERN = re.compile(r"https://steamcommunity\.com/openid/id/(\d{17})")
NONCE_LIFETIME = timedelta(minutes=5)


def return_url():
    return f"{current_app.config['BASE_URL']}{url_for('auth.after_login')}"


def login_url():
    select = "http://specs.openid.net/auth/2.0/identifier_select"
    return f"{STEAM_OPENID_URL}?" + urlencode({
        "openid.ns": "http://specs.openid.net/auth/2.0",
        "openid.mode": "checkid_setup",
        "openid.return_to": return_url(),
        "openid.realm": f"{current_app.config['BASE_URL']}/",
        "openid.identity": select,
        "openid.claimed_id": select,
    })


def verify_steam_login(args):
    """Returns the SteamID64 for a genuine Steam response addressed to this site, else None."""
    claimed_id = args.get("openid.claimed_id", "")
    match = CLAIMED_ID_PATTERN.fullmatch(claimed_id)
    signed = set(args.get("openid.signed", "").split(","))

    if not (match
            and args.get("openid.identity") == claimed_id
            and args.get("openid.mode") == "id_res"
            and args.get("openid.op_endpoint") == STEAM_OPENID_URL
            and args.get("openid.return_to") == return_url()
            and {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce"} <= signed):
        return None

    openid_params = dict(args.items())
    openid_params["openid.mode"] = "check_authentication"
    try:
        response = requests.post(STEAM_OPENID_URL, data=openid_params, timeout=10)
    except requests.exceptions.RequestException as e:
        logging.error("Steam login check failed: %s", type(e).__name__)
        return None

    if "is_valid:true" not in response.text.split():
        return None
    if not use_nonce(args.get("openid.response_nonce", "")):
        return None
    return match.group(1)


def use_nonce(nonce):
    """Each Steam login response works once, and only shortly after Steam issued it."""
    try:
        issued = datetime.strptime(nonce[:20], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return False
    if abs(datetime.now(UTC) - issued) > NONCE_LIFETIME:
        return False

    db.session.add(UsedNonce(digest=hashlib.sha256(nonce.encode()).hexdigest()))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    return True
