"""Hosted PayHere checkout. A return URL NEVER changes an order's status."""

import hashlib, hmac, html, os, re
from decimal import Decimal, InvalidOperation
from uuid import UUID
import httpx
from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from pydantic import Field
from .auth import Input, current, fail, key_header, throttle
from .db import allrows, one, pool, audit

router = APIRouter(prefix="/api/billing")


class Purchase(Input):
    plan_id: str = Field(min_length=1, max_length=80)


def enabled():
    return (
        (
            os.getenv("PAYHERE_MODE", "sandbox") != "live"
            or os.getenv("LIVE_PAYMENTS_APPROVED") == "true"
        )
        and all(
            os.getenv(k)
            for k in ("PAYHERE_MERCHANT_ID", "PAYHERE_MERCHANT_SECRET", "PUBLIC_ORIGIN")
        )
        and os.environ["PUBLIC_ORIGIN"].startswith("https://")
    )


def base():
    return (
        "https://www.payhere.lk"
        if os.getenv("PAYHERE_MODE") == "live"
        else "https://sandbox.payhere.lk"
    )


def md5(s):
    return hashlib.md5(s.encode(), usedforsecurity=False).hexdigest().upper()


def sig(*parts):
    return md5("".join(parts) + md5(os.environ["PAYHERE_MERCHANT_SECRET"]))


def token(oid):
    return hmac.new(
        os.environ["PAYHERE_MERCHANT_SECRET"].encode(),
        ("checkout:" + str(oid)).encode(),
        "sha256",
    ).hexdigest()


def effective(p):
    return max(1, p["price_minor"] * (100 - p["discount"]) // 100)


def journal(c, event, uid, ref, cat, dr, cr, amount, currency):
    c.execute(
        "INSERT INTO journals(event_key,user_id,reference,category,debit,credit,amount_minor,currency)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (event, uid, str(ref), cat, dr, cr, amount, currency),
    )


def locked_order(c, oid):
    uid = one(c, "SELECT user_id FROM orders WHERE id=%s", (oid,))
    if not uid:
        fail(404, "Order not found.")
    one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (uid["user_id"],))
    return one(c, "SELECT * FROM orders WHERE id=%s FOR UPDATE", (oid,))


@router.post("/orders", status_code=201)
def purchase(p: Purchase, u=Depends(current), key=Depends(key_header)):
    if u.get("is_guest"):
        fail(403, "Create an account before purchasing.")
    if not enabled():
        fail(
            503,
            "Checkout is not enabled. A verified PayHere merchant and HTTPS origin are required.",
        )
    throttle("checkout:" + str(u["id"]), 12, 600)
    with pool().connection() as c:
        one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (u["id"],))
        o = one(c, "SELECT * FROM orders WHERE user_id=%s AND idem=%s", (u["id"], key))
        if o and o["plan_id"] != p.plan_id:
            fail(409, "Order key already used for a different package.")
        if not o:
            plan = one(c, "SELECT * FROM plans WHERE enabled AND id=%s", (p.plan_id,))
            if not plan:
                fail(404, "Package not available.")
            if plan["currency"] not in os.getenv("PAYHERE_CURRENCIES", "LKR").split(
                ","
            ):
                fail(409, "Merchant does not accept this currency.")
            o = one(
                c,
                "INSERT INTO orders(user_id,idem,plan_id,name,amount_minor,currency,credits,interval,months,tools,models,daily_limit)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *",
                (
                    u["id"],
                    key,
                    p.plan_id,
                    plan["name"],
                    effective(plan),
                    plan["currency"],
                    plan["credits"],
                    plan["interval"],
                    plan["months"],
                    plan["tools"],
                    plan["models"],
                    plan["daily_limit"],
                ),
            )
        return {
            "id": o["id"],
            "status": o["status"],
            "checkout_path": f"/api/billing/checkout/{o['id']}?ticket={token(o['id'])}",
        }


@router.get("/checkout/{oid}", response_class=HTMLResponse)
def hosted(oid: UUID, ticket: str):
    if not enabled() or not hmac.compare_digest(token(oid), ticket):
        fail(403, "Invalid checkout link.")
    with pool().connection() as c:
        o = one(
            c,
            "SELECT o.*,u.email FROM orders o JOIN users u ON u.id=o.user_id WHERE o.id=%s AND o.status='pending' AND o.created_at>now()-interval '1 day' AND NOT u.suspended",
            (oid,),
        )
    if not o:
        fail(409, "Checkout is no longer pending.")
    amount = f"{Decimal(o['amount_minor']) / 100:.2f}"
    merchant = os.environ["PAYHERE_MERCHANT_ID"]
    origin = os.environ["PUBLIC_ORIGIN"].rstrip("/")
    e = html.escape
    hidden = {
        "merchant_id": merchant,
        "order_id": str(oid),
        "amount": amount,
        "currency": o["currency"],
        "items": o["name"],
        "hash": sig(merchant, str(oid), amount, o["currency"]),
        "return_url": origin + "/?view=billing",
        "cancel_url": origin + "/?view=billing",
        "notify_url": origin + "/api/billing/payhere/notify",
        "email": o["email"],
    }
    inputs = "".join(
        f'<input type="hidden" name="{k}" value="{e(v, quote=True)}">'
        for k, v in hidden.items()
    )
    fields = "".join(
        f'<label>{label}<input required maxlength="100" name="{k}"></label>'
        for k, label in [
            ("first_name", "First name"),
            ("last_name", "Last name"),
            ("phone", "Phone"),
            ("address", "Billing address"),
            ("city", "City"),
            ("country", "Country"),
        ]
    )
    sandbox = (
        "Sandbox · test payments only"
        if os.getenv("PAYHERE_MODE") != "live"
        else "Secure payment"
    )
    return HTMLResponse(
        f'''<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RS AI · Secure checkout</title><style>*{{box-sizing:border-box}}body{{font:16px system-ui;background:#101426;color:#f7f6ff;padding:24px}}main{{max-width:440px;margin:auto}}small{{color:#ad9cff}}label,input{{display:block;width:100%}}label{{margin-top:9px;font-size:13px}}input,button{{background:#1b2033;color:white;border:1px solid #55516e;border-radius:7px;padding:9px}}button{{background:#6656e8;margin:20px 0;width:100%}}</style><main><h1>RS AI</h1><small>{sandbox}</small><h2>{e(o["name"])}</h2><p>{o["currency"]} {amount} · {o["credits"]} credits</p><p>Your billing details go directly to PayHere. Enter card details only on PayHere's hosted page.</p><form method="post" action="{base()}/pay/checkout">{inputs}{fields}<button>Continue to PayHere →</button></form></main></html>''',
        headers={
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "Content-Security-Policy": f"default-src 'none'; style-src 'unsafe-inline'; form-action {base()}; frame-ancestors 'none'",
        },
    )


def paid(c, o, provider_ref, brand=None, last4=None):
    if o["status"] in ("paid", "refunded", "refund_pending", "disputed"):
        return
    if not provider_ref or len(provider_ref) > 128:
        fail(400, "Invalid provider reference.")
    c.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,727304))", (provider_ref,)
    )
    if one(
        c,
        "SELECT id FROM orders WHERE provider_ref=%s AND id!=%s",
        (provider_ref, o["id"]),
    ):
        fail(409, "Provider reference already assigned to another order.")
    ref = "sale:" + str(o["id"])
    uid = o["user_id"]
    cat = {
        "pack": "credit purchases",
        "month": "monthly subscriptions",
        "year": "yearly subscriptions",
    }[o["interval"]]
    journal(
        c,
        ref,
        uid,
        o["id"],
        cat,
        "asset:gateway",
        "income:" + cat,
        o["amount_minor"],
        o["currency"],
    )
    start = one(c, "SELECT now() t")["t"]
    end = None
    if o["months"]:
        s = one(
            c,
            "SELECT greatest(now(),coalesce(max(end_at),now())) AS start_at FROM subscriptions WHERE user_id=%s AND NOT revoked",
            (uid,),
        )
        start = s["start_at"]
        end = one(
            c,
            "SELECT %s::timestamptz + make_interval(months=>%s) AS e",
            (start, o["months"]),
        )["e"]
        c.execute(
            "INSERT INTO subscriptions(order_id,user_id,start_at,end_at)VALUES(%s,%s,%s,%s)",
            (o["id"], uid, start, end),
        )
    c.execute(
        "INSERT INTO lots(user_id,source,ref,order_id,original,remaining,start_at,expires_at)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (uid, o["interval"], ref, o["id"], o["credits"], o["credits"], start, end),
    )
    c.execute(
        "INSERT INTO credit_events(user_id,ref,kind,delta)VALUES(%s,%s,%s,%s)",
        (uid, ref, o["name"], o["credits"]),
    )
    c.execute(
        "UPDATE orders SET status='paid',paid_at=now(),provider_ref=%s,card_brand=%s,card_last4=%s WHERE id=%s",
        (provider_ref, brand, last4, o["id"]),
    )
    c.execute(
        "INSERT INTO notices(user_id,title,body,ref)VALUES(%s,%s,%s,%s)",
        (
            uid,
            "Payment verified",
            f"{o['name']} confirmed. Credits become available {start:%Y-%m-%d} UTC.",
            ref,
        ),
    )


def reverse(c, o, chargeback=False):
    if o["status"] in ("refunded", "disputed"):
        return
    if o["status"] not in ("paid", "refund_pending"):
        fail(409, "Only a settled order can be reversed.")
    from .jobs import finish_holds

    lot = one(c, "SELECT * FROM lots WHERE order_id=%s", (o["id"],))
    ref = "reversal:" + str(o["id"])
    for j in allrows(
        c,
        "SELECT j.* FROM jobs j JOIN holds h ON h.job_id=j.id WHERE h.lot_id=%s",
        (lot["id"],),
    ):
        finish_holds(c, j, False)
        c.execute(
            "UPDATE jobs SET status='failed',error='Payment reversed.',finished_at=now() WHERE id=%s",
            (j["id"],),
        )
    c.execute("UPDATE lots SET remaining=0,held=0 WHERE id=%s", (lot["id"],))
    c.execute(
        "INSERT INTO credit_events(user_id,ref,kind,delta)VALUES(%s,%s,%s,%s)",
        (o["user_id"], ref, "Payment reversal", -lot["remaining"]),
    )
    c.execute("UPDATE subscriptions SET revoked=true WHERE order_id=%s", (o["id"],))
    journal(
        c,
        ref,
        o["user_id"],
        o["id"],
        "refunds",
        "contra:refunds",
        "asset:gateway",
        o["amount_minor"],
        o["currency"],
    )
    c.execute(
        "UPDATE orders SET status=%s WHERE id=%s",
        ("disputed" if chargeback else "refunded", o["id"]),
    )
    if chargeback:
        c.execute("UPDATE users SET suspended=true WHERE id=%s", (o["user_id"],))
    audit(c, None, "billing.reversed", o["id"])


@router.post("/payhere/notify")
async def webhook(req: Request):
    if not enabled():
        fail(503, "Checkout not configured.")
    form = await req.form(max_fields=64)
    return await run_in_threadpool(verify_notification, form)


def verify_notification(form):
    v = {
        k: str(form.get(k, ""))
        for k in [
            "merchant_id",
            "order_id",
            "payhere_amount",
            "payhere_currency",
            "status_code",
            "md5sig",
            "payment_id",
            "method",
            "card_no",
        ]
    }
    if v["merchant_id"] != os.environ["PAYHERE_MERCHANT_ID"] or not hmac.compare_digest(
        sig(
            *(
                v[k]
                for k in [
                    "merchant_id",
                    "order_id",
                    "payhere_amount",
                    "payhere_currency",
                    "status_code",
                ]
            )
        ),
        v["md5sig"].upper(),
    ):
        fail(403, "Invalid payment signature.")
    try:
        oid = UUID(v["order_id"])
        amount = Decimal(v["payhere_amount"]) * 100
    except (ValueError, InvalidOperation):
        fail(400, "Invalid payment notification.")
    with pool().connection() as c:
        o = locked_order(c, oid)
        if (
            not amount.is_finite()
            or amount != o["amount_minor"]
            or v["payhere_currency"] != o["currency"]
        ):
            fail(409, "Order amount or currency mismatch.")
        status = v["status_code"]
        if status == "2":
            brand = (
                v["method"].upper()
                if v["method"].upper()
                in ("VISA", "MASTER", "MASTERCARD", "AMEX", "HNB", "FRIMI")
                else None
            )
            last4 = (
                v["card_no"][-4:]
                if re.fullmatch(r"[\dxX* -]+\d{4}", v["card_no"])
                else None
            )
            paid(c, o, v["payment_id"], brand, last4)
        elif status == "-3":
            reverse(c, o, True)
        elif status in ("-1", "-2") and o["status"] == "pending":
            c.execute(
                "UPDATE orders SET status=%s WHERE id=%s",
                ("cancelled" if status == "-1" else "failed", oid),
            )
        elif status not in ("0", "-1", "-2"):
            fail(400, "Unknown payment state.")
    return {"received": True}


@router.get("/orders")
def orders(u=Depends(current)):
    with pool().connection() as c:
        return allrows(
            c,
            "SELECT id,name,amount_minor,currency,status,provider_ref,card_brand,card_last4,created_at FROM orders WHERE user_id=%s ORDER BY created_at DESC LIMIT 100",
            (u["id"],),
        )


@router.get("/credits")
def credits(u=Depends(current)):
    with pool().connection() as c:
        return {
            "lots": allrows(
                c,
                "SELECT source,remaining,held,start_at,expires_at FROM lots WHERE user_id=%s ORDER BY start_at DESC",
                (u["id"],),
            ),
            "events": allrows(
                c,
                "SELECT kind,delta,created_at FROM credit_events WHERE user_id=%s ORDER BY id DESC LIMIT 150",
                (u["id"],),
            ),
        }


@router.post("/subscriptions/cancel")
def cancel(u=Depends(current)):
    with pool().connection() as c:
        c.execute(
            "UPDATE subscriptions SET reminders=false WHERE user_id=%s AND end_at>now()",
            (u["id"],),
        )
        audit(c, u["id"], "subscription.cancel_renewal")
    return {
        "ok": True,
        "message": "No automatic charges. Paid access continues through the end of your term.",
    }


def merchant(method, path, **kwargs):
    client_id = os.getenv("PAYHERE_APP_ID")
    secret = os.getenv("PAYHERE_APP_SECRET")
    if not enabled() or not client_id or not secret:
        fail(503, "Merchant API credentials and IP authorization are required.")
    try:
        with httpx.Client(timeout=15, trust_env=False) as h:
            tok = h.post(
                base() + "/merchant/v1/oauth/token",
                auth=(client_id, secret),
                data={"grant_type": "client_credentials"},
            )
            tok.raise_for_status()
            r = h.request(
                method,
                base() + "/merchant/v1" + path,
                headers={"Authorization": "Bearer " + tok.json()["access_token"]},
                **kwargs,
            )
            r.raise_for_status()
            return r.json()
    except (httpx.HTTPError, ValueError, KeyError):
        fail(
            502,
            "Merchant API could not confirm the operation. Reconcile before retrying.",
        )
