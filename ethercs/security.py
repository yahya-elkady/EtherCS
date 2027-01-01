"""CSRF protection and rate limiting."""
import hmac
import logging
import secrets

from flask import current_app, jsonify, request, session

from ethercs.cache import cache

# The extension has no CSRF token, so it may only write here. Both only make the server ask Steam.
EXTENSION_PATHS = {"/api/me/process-matching-offers", "/api/me/trade-sent"}
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# Limited even though they are GET requests
LIMITED_GETS = {"/login", "/after-login"}


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _rate_limited():
    if request.method in SAFE_METHODS and request.path not in LIMITED_GETS:
        return False
    who = session.get("user_id") or request.remote_addr
    hits = cache().count(f"rate:{who}:{request.endpoint}", 60)
    return hits > current_app.config["RATE_LIMIT_PER_MINUTE"]


def _from_extension(origin):
    if origin == f"chrome-extension://{current_app.config['EXTENSION_ID']}":
        return True
    # Firefox gives each install a random origin. A web page cannot send this header cross-site.
    return origin.startswith("moz-extension://") and request.headers.get("X-EtherCS-Extension") == "1"


def _cross_site():
    if request.method in SAFE_METHODS:
        return False

    origin = request.headers.get("Origin")
    if origin and _from_extension(origin):
        return request.path.rstrip("/") not in EXTENSION_PATHS
    if origin != f"{request.scheme}://{request.host}":
        return True

    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
    expected = session.get("csrf_token") or ""
    return not expected or not hmac.compare_digest(sent.encode(), expected.encode())


def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if current_app.config["BASE_URL"].startswith("https://"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


def protect_request():
    if _rate_limited():
        return jsonify(success=False, message="Too many requests, try again in a minute"), 429
    if _cross_site():
        logging.warning("Blocked cross-site %s to %s", request.method, request.path)
        return jsonify(success=False, message="Request blocked, reload the page and try again"), 403
    return None
