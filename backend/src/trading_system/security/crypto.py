"""AES-256-GCM encryption for API keys at rest and strict secret redaction."""

from __future__ import annotations

import base64
import os
import re

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_LEN = 12


def generate_master_key() -> str:
    """Return a URL-safe base64-encoded 256-bit key."""
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _decode_master_key(master_key_b64: str) -> bytes:
    raw = base64.urlsafe_b64decode(master_key_b64.encode("ascii"))
    if len(raw) != 32:
        raise ValueError(f"Master encryption key must decode to 32 bytes (AES-256), got {len(raw)}")
    return raw


class SecretBox:
    """AES-256-GCM authenticated encryption for storing exchange credentials at rest."""

    def __init__(self, master_key_b64: str) -> None:
        self._aesgcm = AESGCM(_decode_master_key(master_key_b64))

    def encrypt(self, plaintext: str, aad: bytes = b"binance-key-v1") -> str:
        nonce = os.urandom(NONCE_LEN)
        ct = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), aad)
        return base64.urlsafe_b64encode(nonce + ct).decode("ascii")

    def decrypt(self, ciphertext_b64: str, aad: bytes = b"binance-key-v1") -> str:
        blob = base64.urlsafe_b64decode(ciphertext_b64.encode("ascii"))
        if len(blob) <= NONCE_LEN:
            raise ValueError("Invalid ciphertext payload")
        nonce, ct = blob[:NONCE_LEN], blob[NONCE_LEN:]
        pt = self._aesgcm.decrypt(nonce, ct, aad)
        return pt.decode("utf-8")


def redact_secret(value: str | None) -> str:
    """Redact all characters except first 6 and last 4 (if long enough)."""
    if not value:
        return "<empty>"
    if len(value) <= 12:
        return "***REDACTED***"
    return f"{value[:6]}...{value[-4:]}"


_SENSITIVE_KEY_PATTERN = re.compile(
    r"(api[_-]?key|api[_-]?secret|secret|password|token|authorization|x-mbx-apikey)",
    re.IGNORECASE,
)


def redact_dict(data: dict) -> dict:
    """Recursively redact sensitive fields in log payloads."""
    out = {}
    for k, v in data.items():
        if isinstance(v, dict):
            out[k] = redact_dict(v)
        elif isinstance(v, str) and _SENSITIVE_KEY_PATTERN.search(str(k)):
            out[k] = redact_secret(v)
        else:
            out[k] = v
    return out
