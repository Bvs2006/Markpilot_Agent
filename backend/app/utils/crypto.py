"""Symmetric encryption utilities for sensitive credentials and tokens."""

from __future__ import annotations

import logging
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

logger = logging.getLogger(__name__)


def _load_or_create_fernet_key() -> bytes:
    settings = get_settings()
    if settings.encryption_key:
        return settings.encryption_key.encode("utf-8")

    key_path = Path(settings.secret_key_file)
    if key_path.exists():
        return key_path.read_bytes().strip()

    key = Fernet.generate_key()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(key)
    logger.info("Generated local Fernet key file for token encryption.")
    return key


def _get_fernet() -> Fernet:
    return Fernet(_load_or_create_fernet_key())


def encrypt_secret(plaintext: str | None) -> str | None:
    """Encrypt a sensitive string using Fernet symmetric encryption."""
    if not plaintext:
        return None
    token = _get_fernet().encrypt(plaintext.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_secret(ciphertext: str | None) -> str | None:
    """Decrypt a previously encrypted string."""
    if not ciphertext:
        return None
    try:
        plain = _get_fernet().decrypt(ciphertext.encode("utf-8"))
        return plain.decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored credential token.") from exc
