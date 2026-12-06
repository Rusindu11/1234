"""Operator authentication: password (argon2/bcrypt-style pbkdf2) + TOTP 2FA.

No third-party auth service, no passwords in the repo.  The operator configures:

* ``FAI_USERNAME`` / ``FAI_PASSWORD_HASH`` - pbkdf2_sha256 hash produced by
  ``python -m futures_ai.cli hash-password`` (format ``pbkdf2_sha256$iter$salt$hash``).
* ``FAI_TOTP_SECRET`` - base32 TOTP secret (RFC 6238, 30 s window, 6 digits).
* ``FAI_JWT_SECRET`` - HS256 signing key.

Two-step login is mandatory when ``FAI_REQUIRE_2FA`` is true (default):
``POST /api/auth/login`` with password returns a short-lived ``challenge_token``;
``POST /api/auth/verify`` with the 6-digit code returns the access token.  A
stolen password alone therefore cannot reach the control endpoints.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from ..config import get_settings

ALGO = "HS256"
bearer = HTTPBearer(auto_error=False)

PBKDF2_ITER = 260_000


# --------------------------------------------------------------------------- #
# Password hashing (stdlib only; no native deps)
# --------------------------------------------------------------------------- #
def hash_password(password: str, iterations: int = PBKDF2_ITER, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iters))
        return hmac.compare_digest(dk, expected)
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# TOTP (RFC 6238)
# --------------------------------------------------------------------------- #
def totp_now(secret_b32: str, t: int | None = None, step: int = 30, digits: int = 6) -> str:
    key = base64.b32decode(secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8))
    counter = int((t if t is not None else time.time()) // step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10**digits)).zfill(digits)


def verify_totp(secret_b32: str, code: str, window: int = 1) -> bool:
    now = time.time()
    for w in range(-window, window + 1):
        if hmac.compare_digest(totp_now(secret_b32, now + w * 30), code.strip()):
            return True
    return False


def totp_uri(secret_b32: str, username: str, issuer: str = "futures-ai") -> str:
    return f"otpauth://totp/{issuer}:{username}?secret={secret_b32}&issuer={issuer}&digits=6&period=30"


# --------------------------------------------------------------------------- #
# JWT
# --------------------------------------------------------------------------- #
def _secret() -> str:
    s = get_settings()
    if not s.jwt_secret:
        # A random per-process secret keeps the app usable in dev while making
        # it obvious (tokens die on restart) that it must be configured.
        global _EPHEMERAL
        try:
            return _EPHEMERAL
        except NameError:
            _EPHEMERAL = secrets.token_urlsafe(48)  # noqa: F821
            return _EPHEMERAL
    return s.jwt_secret


def create_token(sub: str, scope: str = "operator", ttl_min: int | None = None) -> str:
    s = get_settings()
    ttl = ttl_min if ttl_min is not None else s.jwt_ttl_min
    now = int(time.time())
    payload = {"sub": sub, "scope": scope, "iat": now, "exp": now + ttl * 60, "iss": "futures-ai"}
    return jwt.encode(payload, _secret(), algorithm=ALGO)


def decode_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, _secret(), algorithms=[ALGO], issuer="futures-ai")
    except JWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"invalid token: {exc}") from exc


# --------------------------------------------------------------------------- #
# FastAPI dependencies
# --------------------------------------------------------------------------- #
class Principal:
    def __init__(self, username: str, scope: str = "operator") -> None:
        self.username = username
        self.scope = scope


def current_principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    if creds is None:
        raise HTTPException(status_code=401, detail="missing bearer token")
    payload = decode_token(creds.credentials)
    if payload.get("scope") != "operator":
        raise HTTPException(status_code=403, detail="operator scope required")
    return Principal(payload.get("sub", "unknown"))


def require_operator(p: Principal = Depends(current_principal)) -> Principal:
    return p
