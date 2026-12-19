"""Encryption of money values in the database (application-level, so a plain SQL query shows nothing useful).

Amounts, balances and share purchases are stored as `enc1:<token>` text (Fernet: AES-128-CBC with an
HMAC, a fresh random IV per value, so equal amounts never look alike). The key is DATA_ENCRYPTION_KEY
in the environment; it never goes into the database. Lose the key and these values are gone for good.

With no key set the values are stored as plain text (and a warning is logged at start), so
development and tests need no setup. Plain values already in a table are still read fine and are
encrypted by `encrypt_existing_values` the next time the server starts with a key.
"""

import logging
from decimal import Decimal

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from .config import settings

log = logging.getLogger("crypto")
PREFIX = "enc1:"

_fernet: Fernet | None = None
_fernet_key = ""


def fernet() -> Fernet | None:
    """The cipher for the configured key, or None when encryption is off."""
    global _fernet, _fernet_key
    key = settings.data_encryption_key.strip()
    if key != _fernet_key:
        _fernet, _fernet_key = (Fernet(key.encode()) if key else None), key
    return _fernet


def encrypt_text(plain: str) -> str:
    cipher = fernet()
    return plain if cipher is None else PREFIX + cipher.encrypt(plain.encode()).decode()


def decrypt_text(stored: str) -> str:
    if not stored.startswith(PREFIX):
        return stored  # a value stored before encryption was switched on
    cipher = fernet()
    if cipher is None:
        raise RuntimeError("Encrypted values found but DATA_ENCRYPTION_KEY is not set")
    try:
        return cipher.decrypt(stored[len(PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("DATA_ENCRYPTION_KEY does not match the key these values were encrypted with") from exc


class EncryptedDecimal(TypeDecorator):
    """A Decimal kept as encrypted text. It can't be summed, sorted or compared in SQL (nothing does)."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else encrypt_text(str(Decimal(value)))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(decrypt_text(value))


def check_key() -> None:
    """Fail at start-up, not on the first request, if the key is malformed."""
    try:
        fernet()
    except ValueError as exc:
        raise RuntimeError("DATA_ENCRYPTION_KEY is not a valid key; make one with: python -m app.crypto") from exc
    if fernet() is None:
        log.warning("DATA_ENCRYPTION_KEY is not set: money values are stored as plain text")


if __name__ == "__main__":
    print(Fernet.generate_key().decode())
