"""Server-local, serialized one-time bootstrap and administrator rotation."""

import argparse, getpass, hmac, os
import pyotp
from .auth import passwords, cipher, throttle
from .db import pool, one, audit, migrate, ready


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["bootstrap", "rotate", "migrate"])
    p.add_argument("--email")
    a = p.parse_args()
    if a.action == "migrate":
        migrate()
        return
    ready()
    if not a.email:
        p.error("--email required")
    email = a.email.strip().lower()
    throttle("admin-cli", 8, 600)
    with pool().connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(727302)")
        u = one(c, "SELECT * FROM users WHERE email=%s FOR UPDATE", (email,))
        if a.action == "bootstrap":
            if one(c, "SELECT key FROM settings WHERE key='bootstrap_used'") or one(
                c, "SELECT id FROM users WHERE role='admin'"
            ):
                raise SystemExit("Bootstrap already consumed.")
            expected = os.getenv("ADMIN_BOOTSTRAP_CODE")
            value = getpass.getpass("One-time server bootstrap code: ")
            if not expected or not hmac.compare_digest(value, expected):
                audit(c, None, "bootstrap.denied")
                c.commit()
                raise SystemExit("Setup declined.")
            if u:
                raise SystemExit("Use a fresh dedicated admin email.")
        else:
            if (
                not u
                or u["role"] != "admin"
                or not passwords.verify(
                    u["password_hash"], getpass.getpass("Current password: ")
                )
                or not pyotp.TOTP(
                    cipher().decrypt(u["otp_secret"].encode()).decode()
                ).verify(getpass.getpass("Current MFA: "))
            ):
                raise SystemExit("Rotation declined.")
        pw = getpass.getpass("New admin password (16+ characters): ")
        if (
            len(pw) < 16
            or len(set(pw)) < 8
            or pw != getpass.getpass("Confirm password: ")
        ):
            raise SystemExit(
                "Use a varied password of at least 16 characters and enter it twice."
            )
        secret = pyotp.random_base32()
        totp = pyotp.TOTP(secret)
        print(
            "Enroll this secret locally in your authenticator, then clear terminal scrollback:",
            totp.provisioning_uri(email, issuer_name="RS AI"),
        )
        if not totp.verify(getpass.getpass("New MFA code: ")):
            raise SystemExit("MFA not verified.")
        enc = cipher().encrypt(secret.encode()).decode()
        ph = passwords.hash(pw)
        if u:
            c.execute(
                "UPDATE users SET password_hash=%s,otp_secret=%s,otp_counter=-1 WHERE id=%s",
                (ph, enc, u["id"]),
            )
            c.execute("DELETE FROM sessions WHERE user_id=%s", (u["id"],))
        else:
            u = one(
                c,
                "INSERT INTO users(email,name,role,password_hash,otp_secret)VALUES(%s,'Administrator','admin',%s,%s)RETURNING id",
                (email, ph, enc),
            )
            c.execute("INSERT INTO settings VALUES('bootstrap_used','true')")
        audit(c, u["id"], "admin." + a.action)
        print(
            "Administrator configured. Remove the bootstrap variable from the deployment."
        )


if __name__ == "__main__":
    main()
