import hmac, os, re, secrets, time
from typing import Annotated, Literal
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .db import allrows, audit, digest, one, pool

router = APIRouter(prefix="/api")
passwords = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
_dummy = passwords.hash(secrets.token_urlsafe(32))


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class Login(Input):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    otp: str = Field(default="", pattern=r"^(?:[0-9]{6})?$")

    @field_validator("email")
    @classmethod
    def email_valid(cls, v):
        v = v.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", v):
            raise ValueError("Invalid email")
        return v


class Registration(Login):
    name: str = Field(min_length=1, max_length=70)
    password: str = Field(min_length=12, max_length=256)


class Google(Input):
    id_token: str = Field(min_length=20, max_length=8192)


class Prefs(Input):
    name: str | None = Field(default=None, min_length=1, max_length=70)
    theme: Literal["light", "dark"] | None = None


def fail(status, msg):
    raise HTTPException(status, msg)


def key_header(idempotency_key: Annotated[str | None, Header()] = None):
    if not idempotency_key or not re.fullmatch(
        r"[a-zA-Z0-9_:.=\-]{12,128}", idempotency_key
    ):
        fail(400, "A valid Idempotency-Key header is required.")
    return idempotency_key


def throttle(key, limit, seconds):
    # An independent transaction: failed logins still consume an attempt.
    slot = int(time.time()) // seconds
    k = digest(f"{key}:{slot}:{seconds}")
    if os.getenv("REDIS_URL"):
        import redis

        cache = redis.Redis.from_url(
            os.environ["REDIS_URL"], socket_timeout=2, socket_connect_timeout=2
        )
        try:
            hits = cache.eval(
                "local n=redis.call('incr',KEYS[1]);if n==1 then redis.call('expire',KEYS[1],ARGV[1]) end;return n",
                1,
                "rs:rate:" + k,
                seconds + 1,
            )
        except redis.RedisError:
            fail(503, "Rate limiter unavailable. Please retry later.")
        finally:
            cache.close()
    else:
        with pool().connection() as c:
            hits = one(
                c,
                "INSERT INTO rate_buckets VALUES(%s,1,now()+make_interval(secs=>%s)) ON CONFLICT(key) DO UPDATE SET hits=rate_buckets.hits+1 RETURNING hits",
                (k, seconds + 1),
            )["hits"]
    if hits > limit:
        fail(429, "Too many attempts. Please try again later.")


def origin_ip(req):
    return req.client.host if req.client else "local"


def auth_limit(req, email):
    throttle("login-ip:" + origin_ip(req), 40, 600)
    throttle("login:" + email, 10, 300)


def token_from(req):
    auth = req.headers.get("authorization", "")
    return auth[7:] if auth.startswith("Bearer ") else req.cookies.get("rs_session", "")


def current(req: Request):
    with pool().connection() as c:
        u = one(
            c,
            "SELECT u.id,u.name,u.email,u.role,u.suspended,u.theme,u.is_guest,s.mfa FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=%s AND expires_at>now() AND NOT deleted",
            (digest(token_from(req)),),
        )
        if not u:
            fail(401, "Sign in to your workspace to continue.")
        if u["suspended"]:
            fail(
                403, "This account is suspended. Contact your workspace administrator."
            )
        return u


def admin(u=Depends(current)):
    if u["role"] != "admin" or not u["mfa"]:
        fail(403, "Administrator access with MFA is required.")
    return u


def browser_cookie(res, value, age):
    # Hosted sites use Lax cookies. An explicitly embedded HTTPS preview instead
    # gets a cookie partitioned by top-level site, never a JS-readable token.
    embedded = os.getenv("EMBEDDED_PREVIEW_COOKIES") == "1"
    res.set_cookie(
        "rs_session",
        value,
        max_age=age,
        httponly=True,
        secure=embedded or os.getenv("COOKIE_SECURE", "true").lower() == "true",
        samesite="none" if embedded else "lax",
        path="/api",
    )
    if embedded:
        # Python <3.14's SimpleCookie does not yet know the Partitioned attribute.
        res.headers["set-cookie"] += "; Partitioned"


def issue(c, req, res, uid, mfa=False):
    token = secrets.token_urlsafe(40)
    hours = 8 if mfa else 168
    c.execute(
        "INSERT INTO sessions(token_hash,user_id,expires_at,mfa) VALUES(%s,%s,now()+make_interval(hours=>%s),%s)",
        (digest(token), uid, hours, mfa),
    )
    audit(c, uid, "auth.session")
    data = {"authenticated": True}
    if req.headers.get("x-rs-client") == "android":
        data["token"] = token
    else:
        browser_cookie(res, token, hours * 3600)
    return data


def welcome(c, u):
    uid = u["id"]
    s = {i["key"]: i["value"] for i in allrows(c, "SELECT * FROM settings")}
    amount = int(s["signup_credits"])
    if amount:
        c.execute(
            "INSERT INTO lots(user_id,source,ref,original,remaining,expires_at)VALUES(%s,'free',%s,%s,%s,now()+make_interval(days=>%s))",
            (uid, "welcome:" + str(uid), amount, amount, int(s["free_expiry_days"])),
        )
        c.execute(
            "INSERT INTO credit_events(user_id,ref,kind,delta) VALUES(%s,%s,'Welcome credits',%s)",
            (uid, "welcome:" + str(uid), amount),
        )
    c.execute(
        "INSERT INTO notices(user_id,title,body,ref)VALUES(%s,'Welcome to RS AI',%s,%s)",
        (
            uid,
            f"Your workspace is ready with {amount} starter credits.",
            "welcome:" + str(uid),
        ),
    )


@router.post("/auth/register", status_code=201)
def register(p: Registration, req: Request, res: Response):
    throttle("signup:" + origin_ip(req), 8, 3600)
    if not p.name.strip():
        fail(422, "A display name is required.")
    ph = passwords.hash(p.password)
    with pool().connection() as c:
        guest = one(
            c,
            "SELECT u.id FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=%s AND s.expires_at>now() AND u.is_guest AND NOT u.suspended AND NOT u.deleted FOR UPDATE OF u",
            (digest(token_from(req)),),
        )
        if guest:
            if one(c, "SELECT id FROM users WHERE email=%s", (p.email,)):
                fail(409, "An account already uses this email.")
            c.execute(
                "UPDATE users SET email=%s,name=%s,password_hash=%s,is_guest=false WHERE id=%s",
                (p.email, p.name.strip(), ph, guest["id"]),
            )
            c.execute("DELETE FROM sessions WHERE user_id=%s", (guest["id"],))
            u = guest
        else:
            u = one(
                c,
                "INSERT INTO users(email,name,password_hash)VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                (p.email, p.name.strip(), ph),
            )
            if not u:
                fail(409, "Unable to register with those details. Try signing in.")
        welcome(c, u)
        return issue(c, req, res, u["id"])


@router.post("/auth/guest", status_code=201)
def guest(req: Request, res: Response):
    throttle("trial:" + origin_ip(req), 8, 3600)
    with pool().connection() as c:
        u = one(
            c,
            "INSERT INTO users(name,email,is_guest)VALUES('Guest creator',%s,true)RETURNING id",
            (secrets.token_hex(16) + "@trial.invalid",),
        )
        ref = "trial:" + str(u["id"])
        amount = 8
        c.execute(
            "INSERT INTO lots(user_id,source,ref,original,remaining,expires_at)VALUES(%s,'trial',%s,%s,%s,now()+interval '1 day')",
            (u["id"], ref, amount, amount),
        )
        c.execute(
            "INSERT INTO credit_events(user_id,ref,kind,delta)VALUES(%s,%s,'Guest trial',%s)",
            (u["id"], ref, amount),
        )
        return issue(c, req, res, u["id"])


def cipher():
    if not os.getenv("ADMIN_ENCRYPTION_KEY"):
        fail(503, "Admin MFA encryption key is not configured.")
    return Fernet(os.environ["ADMIN_ENCRYPTION_KEY"].encode())


@router.post("/auth/login")
def login(p: Login, req: Request, res: Response):
    auth_limit(req, p.email)
    with pool().connection() as c:
        u = one(
            c,
            "SELECT * FROM users WHERE email=%s AND NOT deleted FOR UPDATE",
            (p.email,),
        )
        ok = False
        try:
            ok = (
                passwords.verify((u or {}).get("password_hash") or _dummy, p.password)
                and u is not None
            )
        except VerificationError:
            pass
        if not ok or u["suspended"]:
            audit(c, u["id"] if u else None, "auth.denied")
            c.commit()
            fail(401, "Invalid credentials or account unavailable.")
        mfa = u["role"] == "admin"
        if mfa:
            otp = pyotp.TOTP(cipher().decrypt(u["otp_secret"].encode()).decode())
            step = int(time.time()) // 30
            matched = next(
                (
                    n
                    for n in [step - 1, step, step + 1]
                    if n > u["otp_counter"]
                    and hmac.compare_digest(otp.at(n * 30), p.otp)
                ),
                None,
            )
            if matched is None:
                audit(c, u["id"], "auth.mfa_denied")
                c.commit()
                fail(401, "A fresh authenticator code is required.")
            c.execute("UPDATE users SET otp_counter=%s WHERE id=%s", (matched, u["id"]))
        return issue(c, req, res, u["id"], mfa)


@router.post("/auth/google")
def google_login(p: Google, req: Request, res: Response):
    cid = os.getenv("GOOGLE_CLIENT_ID")
    throttle("google:" + origin_ip(req), 24, 600)
    if not cid:
        fail(503, "Google sign-in is not configured for this deployment.")
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request as GoogleRequest

    try:
        claims = id_token.verify_oauth2_token(p.id_token, GoogleRequest(), cid)
    except ValueError:
        fail(401, "Google identity could not be verified.")
    if claims.get("email_verified") is not True:
        fail(403, "Google email is not verified.")
    with pool().connection() as c:
        u = one(
            c, "SELECT * FROM users WHERE google_sub=%s FOR UPDATE", (claims["sub"],)
        )
        if not u:
            u = one(
                c,
                "INSERT INTO users(name,email,google_sub)VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *",
                (
                    (claims.get("name") or "Creator")[:70],
                    claims["email"].lower(),
                    claims["sub"],
                ),
            )
            if not u:
                fail(409, "Use the original sign-in method for this email.")
            welcome(c, u)
        if u["role"] == "admin" or u["suspended"] or u["deleted"]:
            fail(403, "This sign-in method is unavailable for this account.")
        return issue(c, req, res, u["id"])


@router.post("/auth/logout")
def logout(req: Request, res: Response):
    with pool().connection() as c:
        c.execute(
            "DELETE FROM sessions WHERE token_hash=%s", (digest(token_from(req)),)
        )
    browser_cookie(res, "", 0)
    return {"ok": True}


def active_sub(c, uid):
    return one(
        c,
        "SELECT s.*,o.plan_id,o.name,o.models,o.tools,o.daily_limit FROM subscriptions s JOIN orders o ON o.id=s.order_id WHERE s.user_id=%s AND NOT revoked AND start_at<=now() AND end_at>now() ORDER BY end_at DESC LIMIT 1",
        (uid,),
    )


def balance(c, uid):
    return one(
        c,
        "SELECT COALESCE(sum(remaining-held),0)::bigint AS value FROM lots WHERE user_id=%s AND start_at<=now() AND (expires_at IS NULL OR expires_at>now())",
        (uid,),
    )["value"]


@router.get("/me")
def me(u=Depends(current)):
    with pool().connection() as c:
        sub = active_sub(c, u["id"])
        return {
            **u,
            "balance": balance(c, u["id"]),
            "plan": sub["name"] if sub else "Free workspace",
            "subscription": sub,
            "unread": one(
                c,
                "SELECT count(*) n FROM notices WHERE user_id=%s AND NOT is_read",
                (u["id"],),
            )["n"],
        }


@router.post("/me/preferences")
def preferences(p: Prefs, u=Depends(current)):
    with pool().connection() as c:
        c.execute(
            "UPDATE users SET name=coalesce(%s,name),theme=coalesce(%s,theme) WHERE id=%s",
            (p.name, p.theme, u["id"]),
        )
    return {"ok": True}


@router.get("/notifications")
def notifications(u=Depends(current)):
    with pool().connection() as c:
        return allrows(
            c,
            "SELECT id,title,body,is_read,created_at FROM notices WHERE user_id=%s ORDER BY id DESC LIMIT 100",
            (u["id"],),
        )


@router.post("/notifications/{nid}/read")
def read_notice(nid: int, u=Depends(current)):
    with pool().connection() as c:
        c.execute(
            "UPDATE notices SET is_read=true WHERE user_id=%s AND id=%s", (u["id"], nid)
        )
    return {"ok": True}


class Erase(Input):
    confirmation: Literal["DELETE MY WORKSPACE"]
    password: str = Field(default="", max_length=256)


@router.post("/me/delete")
def erase(p: Erase, req: Request, u=Depends(current)):
    uid = u["id"]
    throttle("erase:" + str(uid), 5, 600)
    with pool().connection() as c:
        account = one(c, "SELECT * FROM users WHERE id=%s FOR UPDATE", (uid,))
        if account["role"] == "admin":
            fail(403, "An administrator cannot delete their privileged identity here.")
        if account["password_hash"]:
            try:
                passwords.verify(account["password_hash"], p.password)
            except VerificationError:
                fail(401, "Password confirmation failed.")
        elif not one(
            c,
            "SELECT user_id FROM sessions WHERE token_hash=%s AND created_at>now()-interval '10 minutes'",
            (digest(token_from(req)),),
        ):
            fail(403, "Sign in again before deleting your account.")
        if one(
            c,
            "SELECT id FROM jobs WHERE user_id=%s AND status IN ('queued','running')",
            (uid,),
        ):
            fail(409, "Wait for running requests to finish.")
        if one(
            c,
            "SELECT id FROM orders WHERE user_id=%s AND status IN ('pending','refund_pending')",
            (uid,),
        ):
            fail(409, "Resolve pending payments or refunds before deletion.")
        c.execute("DELETE FROM threads WHERE user_id=%s", (uid,))
        c.execute("DELETE FROM files WHERE user_id=%s", (uid,))
        c.execute("UPDATE jobs SET prompt='',error=NULL WHERE user_id=%s", (uid,))
        c.execute("DELETE FROM notices WHERE user_id=%s", (uid,))
        c.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        c.execute(
            "UPDATE subscriptions SET reminders=false,revoked=true WHERE user_id=%s",
            (uid,),
        )
        c.execute(
            "UPDATE users SET deleted=true,suspended=true,name='Deleted account',email=%s,password_hash=NULL,google_sub=NULL WHERE id=%s",
            (str(uid) + "@deleted.invalid", uid),
        )
        audit(c, uid, "privacy.erased")
    return {"ok": True}
