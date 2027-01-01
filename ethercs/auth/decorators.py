from functools import wraps

from flask import current_app, jsonify, redirect, session, url_for


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return wrapper


def authorization_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify(success=False, reason="Not Authorized"), 401
        return f(*args, **kwargs)
    return wrapper


def developer_only(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('user_id') not in current_app.config["DEVELOPER_IDS"]:
            return redirect(url_for('listings.home'))
        return f(*args, **kwargs)
    return wrapper
