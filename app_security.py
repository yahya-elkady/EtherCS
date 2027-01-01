"""CSRF protection and rate limiting."""
import hmac
import logging
import secrets
import time
from collections import defaultdict, deque

from flask import current_app, jsonify, request, session

EXTENSION_ORIGIN = "chrome-extension://knfiljkpnoalgndfebfmninnafckckbf"
# The extension has no CSRF token, so it may only write here
EXTENSION_PATHS = {"/api/me/process-matching-offers"}
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# Limited even though they are GET requests
LIMITED_GETS = {"/login", "/after-login"}

_hits = defaultdict(deque) # per process; moves to Redis with the Step 2 worker


def reset_rate_limits():
    _hits.clear()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _rate_limited():
    if request.method in SAFE_METHODS and request.path not in LIMITED_GETS:
        return False

    now = time.monotonic()
    hits = _hits[(session.get("user_id") or request.remote_addr, request.endpoint)]
    while hits and hits[0] <= now - 60:
        hits.popleft()
    if len(hits) >= current_app.config["RATE_LIMIT_PER_MINUTE"]:
        return True
    hits.append(now)
    return False


def _cross_site():
    if request.method in SAFE_METHODS:
        return False

    origin = request.headers.get("Origin")
    if origin == EXTENSION_ORIGIN:
        return request.path.rstrip("/") not in EXTENSION_PATHS
    if origin != f"{request.scheme}://{request.host}":
        return True

    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
    expected = session.get("csrf_token") or ""
    return not expected or not hmac.compare_digest(sent.encode(), expected.encode())


def protect_request():
    if _rate_limited():
        return jsonify(success=False, message="Too many requests, try again in a minute"), 429
    if _cross_site():
        logging.warning("Blocked cross-site %s to %s", request.method, request.path)
        return jsonify(success=False, message="Request blocked, reload the page and try again"), 403
    return None
