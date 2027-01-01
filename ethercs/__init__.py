import logging
import os
from urllib.parse import urlencode

from flask import Flask, session
from flask_migrate import Migrate
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix

from ethercs import cache, config, monitoring
from ethercs.errors import register_error_pages
from ethercs.models import db
from ethercs.security import csrf_token, protect_request, security_headers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
migrate = Migrate()


def _include_in_migrations(item, name, type_, reflected, compare_to):
    # Orders replaced `transactions`; the old table is kept, not dropped
    return not (type_ == "table" and name == "transactions")


def _set_up_logging(target):
    """Does nothing if logging is already configured."""
    options = {"level": logging.INFO, "format": "%(asctime)s - %(levelname)s - %(message)s"}
    if target != "-":
        path = os.path.join(ROOT, target)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        options["filename"] = path
    logging.basicConfig(**options)


def create_app(environment=None, overrides=None):
    """The database schema comes from `flask db upgrade`; nothing is created here."""
    from ethercs.admin.routes import bp as admin
    from ethercs.auth.routes import bp as auth
    from ethercs.commands import register_commands
    from ethercs.escrow.routes import bp as escrow
    from ethercs.listings.routes import bp as listings
    from ethercs.models import Notification
    from ethercs.orders.routes import bp as orders
    from ethercs.support.routes import bp as support
    from ethercs.support.routes import role_of
    from ethercs.trading.routes import bp as trading

    app = Flask(__name__)
    app.config.update(config.load(environment))
    app.config.update(overrides or {})
    _set_up_logging(app.config["LOG_FILE"])

    monitoring.init(app.config["SENTRY_DSN"], app.config["APP_ENV"])
    if app.config["TRUST_PROXY"]:
        # Without this the site sees http from the proxy and refuses every form
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.get("/healthz")
    def healthz():
        db.session.execute(text("SELECT 1"))
        return {"ok": True}

    db.init_app(app)
    migrate.init_app(app, db, directory=os.path.join(ROOT, "migrations"),
                     include_object=_include_in_migrations)
    cache.init_app(app)

    app.add_template_filter(lambda filters: urlencode(filters, doseq=True), "urlencode_lists")

    def for_the_nav():
        user_id = session.get("user_id")
        if not user_id:
            return {"unread": 0, "staff": False}
        return {"unread": Notification.query.filter_by(user_id=user_id, is_read=False).count(),
                "staff": bool(role_of(user_id))}

    app.context_processor(for_the_nav)
    app.before_request(protect_request)
    app.after_request(security_headers)
    app.jinja_env.globals["csrf_token"] = csrf_token  # also inside imported macros

    for blueprint in (auth, listings, orders, trading, support, escrow, admin):
        app.register_blueprint(blueprint)
    register_commands(app)
    register_error_pages(app)
    return app
