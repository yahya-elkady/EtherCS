"""Encryption for secrets stored in the database."""
from cryptography.fernet import Fernet
from flask import current_app


def _fernet():
    key = current_app.config.get("FERNET_KEY")
    if not key:
        raise ValueError("FERNET_KEY is not set in the environment.")
    return Fernet(key.encode())


def encrypt(plaintext):
    return _fernet().encrypt(plaintext.encode())


def decrypt(ciphertext):
    return _fernet().decrypt(ciphertext).decode()
