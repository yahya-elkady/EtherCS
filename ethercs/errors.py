"""Error pages. API calls get JSON, people get a page that says what to do."""
import logging

from flask import jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException

from ethercs.models import db

MESSAGES = {
    403: "You do not have access to that.",
    404: "That page does not exist, or the item is gone.",
    405: "That action is not available this way.",
    500: "Something went wrong on our side. Nothing was charged twice; try again in a moment.",
}


def fail(message, status):
    if request.path.startswith("/api/"):
        return jsonify(success=False, message=message), status
    user = None
    if status != 500 and session.get("user_id"):
        from ethercs.auth.queries import get_user_by_user_id
        user = get_user_by_user_id(session["user_id"])
    return render_template("error.html", message=message, status=status, user=user), status


def register_error_pages(app):
    @app.errorhandler(HTTPException)
    def http_error(error):
        return fail(MESSAGES.get(error.code, error.description), error.code)

    @app.errorhandler(Exception)
    def unexpected(error):
        logging.exception("Unhandled error")
        db.session.rollback()
        return fail(MESSAGES[500], 500)
