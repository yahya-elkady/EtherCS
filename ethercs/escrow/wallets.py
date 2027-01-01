"""Linking a wallet by signing a message with it (Sign-In with Ethereum, EIP-4361)."""
import secrets
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

from eth_account import Account
from eth_account.messages import encode_defunct
from eth_utils import is_address, to_checksum_address
from flask import current_app, session

LIFETIME = 600


def challenge(address):
    """The message to sign, or None if that is not an address."""
    if not isinstance(address, str) or not is_address(address):
        return None
    address = to_checksum_address(address)
    base = current_app.config["BASE_URL"]
    message = (f"{urlsplit(base).netloc} wants you to sign in with your Ethereum account:\n{address}\n\n"
               f"Link this wallet to your EtherCS account.\n\n"
               f"URI: {base}\nVersion: 1\nChain ID: {current_app.config['CHAIN_ID'] or 137}\n"
               f"Nonce: {secrets.token_hex(16)}\nIssued At: {datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}")
    session["wallet_challenge"] = [message, address, int(time.time())]
    return message


def verify(signature):
    """The address that signed this session's message, or None. Each message works once."""
    message, address, issued = session.pop("wallet_challenge", [None, None, 0])
    if not message or time.time() - issued > LIFETIME or not isinstance(signature, str):
        return None
    try:
        signer = Account.recover_message(encode_defunct(text=message), signature=signature)
    except Exception:
        return None
    return address if signer == address else None
