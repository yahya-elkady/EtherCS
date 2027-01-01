"""
Settings for each environment, chosen by APP_ENV: development (default), staging, production, test.

Values come from environment variables, or from .env on a developer's machine.
"""
import os

from dotenv import load_dotenv

load_dotenv()

ENVIRONMENTS = ("development", "staging", "production", "test")
REQUIRED_WHEN_DEPLOYED = ("DB_URI", "SECRET_KEY", "FERNET_KEY", "REDIS_URL", "BASE_URL")


def load(environment=None):
    environment = environment or os.getenv("APP_ENV") or "development"
    if environment not in ENVIRONMENTS:
        raise ValueError(f"APP_ENV must be one of {', '.join(ENVIRONMENTS)}")

    deployed = environment in ("staging", "production")
    if deployed:
        missing = [name for name in REQUIRED_WHEN_DEPLOYED if not os.getenv(name)]
        if missing:
            raise ValueError(f"Missing settings for {environment}: {', '.join(missing)}")

    base_url = (os.getenv("BASE_URL") or "http://ethercs.com:3000").rstrip("/")
    if deployed and not base_url.startswith("https://"):
        raise ValueError(f"BASE_URL must use https in {environment}")

    return {
        "APP_ENV": environment,
        "TESTING": False,
        "BASE_URL": base_url,
        "SECRET_KEY": os.getenv("SECRET_KEY"),
        "FERNET_KEY": os.getenv("FERNET_KEY"),
        "STEAM_API_KEY": os.getenv("STEAM_API_KEY"),
        "SQLALCHEMY_DATABASE_URI": os.getenv("DB_URI"),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "REDIS_URL": os.getenv("REDIS_URL"),
        # Set only behind a reverse proxy that overwrites the X-Forwarded headers
        "TRUST_PROXY": os.getenv("TRUST_PROXY") == "1",
        "SENTRY_DSN": os.getenv("SENTRY_DSN"),

        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_HTTPONLY": True,
        # A Secure cookie is never sent over http, so it follows the site's own scheme
        "SESSION_COOKIE_SECURE": base_url.startswith("https://"),
        "RATE_LIMIT_PER_MINUTE": 30,

        # Lets "Buy" succeed with a simulated payment. Never in production.
        "ALLOW_MOCK_PAYMENTS": environment != "production" and os.getenv("ALLOW_MOCK_PAYMENTS") == "1",
        "DEVELOPER_IDS": {int(i) for i in os.getenv("DEVELOPER_IDS", "").split(",") if i.strip()},

        # "simulated", or "chain": the escrow contract, on a test network only
        "PAYMENT_BACKEND": os.getenv("PAYMENT_BACKEND") or "simulated",
        "CHAIN_ID": int(os.getenv("CHAIN_ID") or 0),
        "CHAIN_RPC_URL": os.getenv("CHAIN_RPC_URL"),
        "ESCROW_ADDRESS": os.getenv("ESCROW_ADDRESS"),
        "USDC_ADDRESS": os.getenv("USDC_ADDRESS"),
        # Test networks only. Mainnet would need a key held by a key management service
        "CHAIN_VERIFIER_KEY": os.getenv("CHAIN_VERIFIER_KEY"),
        "CHAIN_BLOCK": os.getenv("CHAIN_BLOCK") or "finalized",

        # The browser extension's ID. A store release gets its own; this is the unpacked one.
        "EXTENSION_ID": os.getenv("EXTENSION_ID") or "knfiljkpnoalgndfebfmninnafckckbf",

        # Lets the worker download the item list once a day
        "CATALOG_REFRESH": os.getenv("CATALOG_REFRESH") == "1",

        "FEE_BPS": 150,  # seller fee, 1.5%, taken only from a completed sale

        # Dollars. 0 means no cap
        "ORDER_LIMIT": int(os.getenv("ORDER_LIMIT") or (50 if environment == "production" else 0)),
        "HELD_LIMIT": int(os.getenv("HELD_LIMIT") or (2000 if environment == "production" else 0)),

        # Email alerts are off until an SMTP server is set
        "SMTP_HOST": os.getenv("SMTP_HOST"),
        "SMTP_PORT": int(os.getenv("SMTP_PORT") or 587),
        "SMTP_USER": os.getenv("SMTP_USER"),
        "SMTP_PASSWORD": os.getenv("SMTP_PASSWORD"),
        "MAIL_FROM": os.getenv("MAIL_FROM") or "alerts@ethercs.com",

        "INVENTORY_CACHE_SECONDS": 120,
        "WORKER_INTERVAL_SECONDS": 180,
        "LOG_FILE": os.getenv("LOG_FILE") or ("-" if deployed else "logs/app.log"),
    }
