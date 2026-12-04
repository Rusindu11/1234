"""Authentication: PBKDF2 password hashing, JWT with refresh token rotation, and TOTP 2FA."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pyotp

JWT_ALGORITHM = "HS256"


def hash_password(password: str, iterations: int = 310_000) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iter_s, salt_b64, dk_b64 = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iter_s))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def verify_totp(secret: str, code: str, valid_window: int = 1) -> bool:
    if not secret or not code:
        return False
    totp = pyotp.TOTP(secret)
    return bool(totp.verify(code.strip(), valid_window=valid_window))


def totp_provisioning_uri(secret: str, username: str, issuer: str = "AIFuturesTrader") -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=issuer)


class TokenManager:
    """Issues short-lived JWT access tokens and rotating single-use refresh tokens."""

    def __init__(
        self,
        secret_key: str,
        access_ttl_minutes: int = 15,
        refresh_ttl_days: int = 7,
    ) -> None:
        if len(secret_key) < 32:
            raise ValueError("JWT secret_key must be at least 32 characters")
        self._secret = secret_key
        self._access_ttl = timedelta(minutes=access_ttl_minutes)
        self._refresh_ttl = timedelta(days=refresh_ttl_days)
        # Map refresh_jti -> {"sub": username, "family": family_id, "revoked": bool, "used": bool}
        self._refresh_store: dict[str, dict[str, Any]] = {}

    def issue_token_pair(self, username: str, family_id: str | None = None) -> dict[str, str]:
        now = datetime.now(timezone.utc)
        fam = family_id or secrets.token_hex(16)
        access_jti = secrets.token_hex(16)
        refresh_jti = secrets.token_hex(16)

        access_token = jwt.encode(
            {
                "sub": username,
                "type": "access",
                "jti": access_jti,
                "iat": int(now.timestamp()),
                "exp": int((now + self._access_ttl).timestamp()),
            },
            self._secret,
            algorithm=JWT_ALGORITHM,
        )
        refresh_token = jwt.encode(
            {
                "sub": username,
                "type": "refresh",
                "jti": refresh_jti,
                "fam": fam,
                "iat": int(now.timestamp()),
                "exp": int((now + self._refresh_ttl).timestamp()),
            },
            self._secret,
            algorithm=JWT_ALGORITHM,
        )
        self._refresh_store[refresh_jti] = {
            "sub": username,
            "fam": fam,
            "used": False,
            "revoked": False,
        }
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
        }

    def verify_access_token(self, token: str) -> dict[str, Any]:
        payload = jwt.decode(token, self._secret, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise jwt.InvalidTokenError("Not an access token")
        return payload

    def rotate_refresh_token(self, refresh_token: str) -> dict[str, str]:
        """Single-use refresh rotation. Reuse of a rotated token revokes the entire token family."""
        payload = jwt.decode(refresh_token, self._secret, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "refresh":
            raise jwt.InvalidTokenError("Not a refresh token")

        jti = payload["jti"]
        fam = payload["fam"]
        sub = payload["sub"]
        record = self._refresh_store.get(jti)
        if record is None or record["revoked"]:
            raise jwt.InvalidTokenError("Refresh token revoked or unknown")

        if record["used"]:
            # Possible token theft! Revoke entire family immediately.
            for rec in self._refresh_store.values():
                if rec["fam"] == fam:
                    rec["revoked"] = True
            raise jwt.InvalidTokenError("Refresh token replay detected; session family revoked")

        record["used"] = True
        return self.issue_token_pair(sub, family_id=fam)

    def revoke_all_for_user(self, username: str) -> None:
        for rec in self._refresh_store.values():
            if rec["sub"] == username:
                rec["revoked"] = True
