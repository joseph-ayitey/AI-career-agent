"""Encryption for Gmail OAuth tokens, with a key used for nothing else (spec, data model)."""

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class TokenKeyMissing(Exception):
    pass


def _fernet() -> Fernet:
    key = get_settings().gmail_token_key
    if not key:
        raise TokenKeyMissing("GMAIL_TOKEN_KEY is not set")
    return Fernet(key.encode())


def encrypt_token(token: str) -> bytes:
    return _fernet().encrypt(token.encode())


def decrypt_token(blob: bytes) -> str | None:
    try:
        return _fernet().decrypt(blob).decode()
    except (InvalidToken, TokenKeyMissing):
        return None
