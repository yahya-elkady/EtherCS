from flask import Blueprint, abort, current_app, session

from ethercs.auth.decorators import developer_only

bp = Blueprint("admin", __name__)


@bp.route("/debug")
@developer_only
def debug():
    if current_app.config["APP_ENV"] not in ("development", "test"):
        abort(404)
    return dict(session)
