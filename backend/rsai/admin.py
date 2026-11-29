import csv, io
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, Response
from pydantic import Field
from psycopg.types.json import Jsonb
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from . import billing
from .auth import Input, admin, fail, key_header
from .db import allrows, audit, digest, one, pool

router = APIRouter(prefix="/api/admin", dependencies=[Depends(admin)])


class Plan(Input):
    id: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    name: str = Field(min_length=1, max_length=70)
    interval: Literal["pack", "month", "year"]
    months: int = Field(ge=0, le=120)
    price_minor: int = Field(gt=0, le=999999999)
    currency: Literal["LKR", "USD"]
    credits: int = Field(gt=0, le=100000000)
    discount: int = Field(ge=0, le=95, default=0)
    enabled: bool = True
    daily_limit: int = Field(ge=1, le=100000)
    tools: list[str] = Field(default_factory=list, max_length=30)
    models: list[str] = Field(default_factory=list, max_length=100)


class Model(Input):
    id: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    name: str = Field(min_length=1, max_length=70)
    provider: Literal["ollama", "compatible", "openai", "search"]
    engine: str = Field(pattern=r"^[\w./:-]{1,140}$")
    tools: list[str] = Field(min_length=1, max_length=30)
    credits: int = Field(ge=0, le=100000)
    priority: int = Field(ge=0, le=10000)
    premium: bool = False
    enabled: bool = True
    estimate_minor: Decimal | None = Field(default=None, ge=0, le=999999)
    currency: Literal["LKR", "USD"] = "LKR"


class Availability(Input):
    enabled: bool


class UserAction(Input):
    suspended: bool


class Adjustment(Input):
    amount: int = Field(ge=-1000000, le=1000000)
    kind: Literal["bonus", "promotion", "adjustment"]
    reason: str = Field(min_length=4, max_length=140)
    days: int = Field(default=30, ge=1, le=3650)


class Expense(Input):
    category: Literal[
        "gpu",
        "hosting",
        "database",
        "storage",
        "gateway fees",
        "marketing",
        "ai provider",
        "other expense",
        "other income",
        "payable settlement",
    ]
    amount_minor: int = Field(gt=0, le=999999999)
    currency: Literal["LKR", "USD"]
    reference: str = Field(min_length=2, max_length=120)
    unpaid: bool = False


class Cost(Input):
    amount_minor: int = Field(ge=0, le=999999999)
    reference: str = Field(min_length=2, max_length=120)


class SysConfig(Input):
    signup_credits: int = Field(ge=0, le=100000)
    free_daily_limit: int = Field(ge=1, le=10000)
    free_expiry_days: int = Field(ge=1, le=3650)


def once(c, u, key, action, body):
    fp = digest(action + body.model_dump_json())
    r = one(
        c,
        "INSERT INTO admin_ops VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING idem",
        (key, fp, u["id"]),
    )
    if not r:
        old = one(c, "SELECT * FROM admin_ops WHERE idem=%s", (key,))
        if old["fingerprint"] != fp or old["admin_id"] != u["id"]:
            fail(409, "Idempotency key conflict.")
    return bool(r)


def valid_tools(c, tools):
    if set(tools) - {i["id"] for i in allrows(c, "SELECT id FROM features")}:
        fail(422, "Unknown tool in selection.")


@router.get("/config")
def config(u=Depends(admin)):
    with pool().connection() as c:
        audit(c, u["id"], "admin.config.read")
        return {
            "models": allrows(c, "SELECT * FROM models ORDER BY priority,id"),
            "plans": allrows(c, "SELECT * FROM plans ORDER BY price_minor"),
            "features": allrows(c, "SELECT * FROM features ORDER BY id"),
            "settings": {
                i["key"]: i["value"]
                for i in allrows(
                    c,
                    "SELECT * FROM settings WHERE key IN ('signup_credits','free_daily_limit','free_expiry_days')",
                )
            },
        }


@router.post("/plans")
def plans(p: Plan, u=Depends(admin)):
    if (p.interval == "pack") != (p.months == 0):
        fail(
            422, "Credit packs have no term; subscriptions require a positive duration."
        )
    with pool().connection() as c:
        valid_tools(c, p.tools)
        if set(p.models) - {m["id"] for m in allrows(c, "SELECT id FROM models")}:
            fail(422, "Unknown model in plan.")
        c.execute(
            """INSERT INTO plans(id,name,interval,months,price_minor,currency,credits,discount,enabled,daily_limit,tools,models)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)ON CONFLICT(id) DO UPDATE SET (name,interval,months,price_minor,currency,credits,discount,enabled,daily_limit,tools,models)=(excluded.name,excluded.interval,excluded.months,excluded.price_minor,excluded.currency,excluded.credits,excluded.discount,excluded.enabled,excluded.daily_limit,excluded.tools,excluded.models)""",
            tuple(p.model_dump().values()),
        )
        audit(c, u["id"], "plan.configure", p.id)
    return {"ok": True}


@router.post("/models")
def models(p: Model, u=Depends(admin)):
    with pool().connection() as c:
        valid_tools(c, p.tools)
        c.execute(
            """INSERT INTO models(id,name,provider,engine,tools,credits,priority,premium,enabled,estimate_minor,currency)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)ON CONFLICT(id) DO UPDATE SET (name,provider,engine,tools,credits,priority,premium,enabled,estimate_minor,currency)=(excluded.name,excluded.provider,excluded.engine,excluded.tools,excluded.credits,excluded.priority,excluded.premium,excluded.enabled,excluded.estimate_minor,excluded.currency)""",
            tuple(p.model_dump().values()),
        )
        audit(c, u["id"], "model.configure", p.id)
    return {"ok": True}


@router.post("/features/{fid}")
def toggle(fid: str, p: Availability, u=Depends(admin)):
    with pool().connection() as c:
        if not c.execute(
            "UPDATE features SET enabled=%s WHERE id=%s", (p.enabled, fid)
        ).rowcount:
            fail(404, "Unknown feature.")
        audit(c, u["id"], "feature.toggle", fid)
    return {"ok": True}


@router.post("/settings")
def update_settings(p: SysConfig, u=Depends(admin)):
    with pool().connection() as c:
        for k, v in p.model_dump().items():
            c.execute("UPDATE settings SET value=%s WHERE key=%s", (Jsonb(v), k))
        audit(c, u["id"], "settings.update")
    return {"ok": True}


@router.get("/users")
def users(
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1, le=100000),
    u=Depends(admin),
):
    with pool().connection() as c:
        audit(c, u["id"], "users.read")
        return allrows(
            c,
            "SELECT id,name,email,role,suspended,deleted,created_at FROM users WHERE email ILIKE %s OR name ILIKE %s ORDER BY created_at DESC LIMIT 50 OFFSET %s",
            ("%" + q + "%", "%" + q + "%", (page - 1) * 50),
        )


@router.post("/users/{uid}")
def suspend(uid: UUID, p: UserAction, u=Depends(admin)):
    with pool().connection() as c:
        if not c.execute(
            "UPDATE users SET suspended=%s WHERE id=%s AND role<>'admin' AND NOT deleted",
            (p.suspended, uid),
        ).rowcount:
            fail(409, "Cannot change that account.")
        c.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        audit(c, u["id"], "user.suspend" if p.suspended else "user.restore", uid)
    return {"ok": True}


@router.post("/users/{uid}/credits")
def adjust(uid: UUID, p: Adjustment, u=Depends(admin), key=Depends(key_header)):
    if not p.amount:
        fail(422, "Amount must be non-zero.")
    with pool().connection() as c:
        if not once(c, u, key, "adjust:" + str(uid), p):
            return {"ok": True}
        if not one(
            c, "SELECT id FROM users WHERE id=%s AND NOT deleted FOR UPDATE", (uid,)
        ):
            fail(404, "Unknown user.")
        ref = "admin:" + key
        if p.amount > 0:
            c.execute(
                "INSERT INTO lots(user_id,source,ref,original,remaining,expires_at)VALUES(%s,%s,%s,%s,%s,now()+make_interval(days=>%s))",
                (uid, p.kind, ref, p.amount, p.amount, p.days),
            )
        else:
            left = -p.amount
            for lot in allrows(
                c,
                "SELECT * FROM lots WHERE user_id=%s AND start_at<=now() AND (expires_at IS NULL OR expires_at>now()) AND remaining>held ORDER BY expires_at NULLS LAST,id FOR UPDATE",
                (uid,),
            ):
                n = min(left, lot["remaining"] - lot["held"])
                c.execute(
                    "UPDATE lots SET remaining=remaining-%s WHERE id=%s", (n, lot["id"])
                )
                left -= n
                if left == 0:
                    break
            if left:
                fail(409, "Adjustment exceeds available balance.")
        c.execute(
            "INSERT INTO credit_events(user_id,kind,delta,ref)VALUES(%s,%s,%s,%s)",
            (uid, p.kind + ": " + p.reason, p.amount, ref),
        )
        audit(c, u["id"], "credits." + p.kind, f"{uid}:{p.amount}:{p.reason}")
    return {"ok": True}


@router.post("/expenses")
def expense(p: Expense, u=Depends(admin), key=Depends(key_header)):
    with pool().connection() as c:
        if not once(c, u, key, "expense", p):
            return {"ok": True}
        dr = "expense:" + p.category
        cr = "liability:payable" if p.unpaid else "asset:cash"
        if p.category == "other income":
            dr, cr = "asset:cash", "income:other"
        if p.category == "payable settlement":
            c.execute("SELECT pg_advisory_xact_lock(727303)")
            owed = one(
                c,
                "SELECT -coalesce(sum(signed_minor),0) n FROM ledger_lines WHERE account='liability:payable' AND currency=%s",
                (p.currency,),
            )["n"]
            if p.amount_minor > owed:
                fail(409, "Settlement exceeds outstanding invoices.")
            dr, cr = "liability:payable", "asset:cash"
        billing.journal(
            c,
            "expense:" + key,
            None,
            p.reference,
            p.category,
            dr,
            cr,
            p.amount_minor,
            p.currency,
        )
        audit(c, u["id"], "finance.post", p.reference)
    return {"ok": True}


@router.post("/usage/{usage_id}/reconcile")
def cost(usage_id: int, p: Cost, u=Depends(admin), key=Depends(key_header)):
    with pool().connection() as c:
        if not once(c, u, key, "cost:" + str(usage_id), p):
            return {"ok": True}
        row = one(c, "SELECT * FROM usage WHERE id=%s FOR UPDATE", (usage_id,))
        if not row:
            fail(404, "Usage not found.")
        if row["actual_cost_minor"] is not None:
            fail(409, "Cost already reconciled.")
        if p.amount_minor:
            billing.journal(
                c,
                "usage:" + str(usage_id),
                row["user_id"],
                p.reference,
                "ai provider",
                "expense:ai provider",
                "liability:payable",
                p.amount_minor,
                row["currency"],
            )
        c.execute(
            "UPDATE usage SET actual_cost_minor=%s WHERE id=%s",
            (p.amount_minor, usage_id),
        )
        audit(c, u["id"], "usage.reconcile", usage_id)
    return {"ok": True}


@router.get("/payments")
def payments(
    status: str = "",
    q: str = Query("", max_length=120),
    page: int = Query(1, ge=1, le=100000),
    u=Depends(admin),
):
    with pool().connection() as c:
        audit(c, u["id"], "payments.read")
        return allrows(
            c,
            "SELECT id,user_id,name,amount_minor,currency,status,provider_ref,card_brand,card_last4,created_at,reconciled_at FROM orders WHERE (%s='' OR status=%s) AND (id::text ILIKE %s OR user_id::text ILIKE %s OR provider_ref ILIKE %s) ORDER BY created_at DESC LIMIT 50 OFFSET %s",
            (status, status, *(["%" + q + "%"] * 3), (page - 1) * 50),
        )


@router.post("/payments/{oid}/reconcile")
def reconcile(oid: UUID, u=Depends(admin)):
    data = billing.merchant("GET", "/payment/search", params={"order_id": str(oid)})
    rows = data.get("data") or []
    if data.get("status") != 1 or not isinstance(rows, list):
        fail(409, "Provider has not confirmed this order.")
    with pool().connection() as c:
        o = billing.locked_order(c, oid)
        matched = False
        for r in rows:
            if (
                str(r.get("order_id")) != str(oid)
                or r.get("currency") != o["currency"]
                or Decimal(str(r.get("amount", 0))) * 100 != o["amount_minor"]
            ):
                continue
            if o["provider_ref"] and str(r.get("payment_id")) != o["provider_ref"]:
                continue
            if r.get("status") == "RECEIVED":
                billing.paid(c, o, str(r["payment_id"]))
                matched = True
                break
            if r.get("status") in ("REFUNDED", "CHARGEBACKED"):
                if (
                    r.get("refund")
                    and Decimal(str(r["refund"]["amount"])) * 100 != o["amount_minor"]
                ):
                    fail(409, "Partial refund requires manual accounting review.")
                billing.reverse(c, o, r["status"] == "CHARGEBACKED")
                matched = True
                break
            if r.get("status") == "REFUND FAILED" and o["status"] == "refund_pending":
                c.execute("UPDATE lots SET held=0 WHERE order_id=%s", (oid,))
                c.execute("UPDATE orders SET status='paid' WHERE id=%s", (oid,))
                audit(c, u["id"], "refund.declined", oid)
                matched = True
                break
        if not matched:
            fail(409, "No matching settled payment. Manual review required.")
        c.execute("UPDATE orders SET reconciled_at=now() WHERE id=%s", (oid,))
        audit(c, u["id"], "payment.reconciled", oid)
    return {"ok": True}


@router.post("/payments/{oid}/refund")
def refund(oid: UUID, u=Depends(admin)):
    # Persist intent BEFORE network I/O. Timeouts stay pending; never blindly retry.
    import os

    if not os.getenv("PAYHERE_APP_ID") or not os.getenv("PAYHERE_APP_SECRET"):
        fail(503, "Merchant refund API is not configured.")
    with pool().connection() as c:
        o = billing.locked_order(c, oid)
        if o["status"] != "paid" or not o["reconciled_at"]:
            fail(409, "Reconcile a paid order before requesting a refund.")
        lot = one(c, "SELECT * FROM lots WHERE order_id=%s", (oid,))
        if lot["held"] or lot["remaining"] != lot["original"]:
            fail(409, "Only wholly unused, unreserved packages can be refunded here.")
        c.execute("UPDATE orders SET status='refund_pending' WHERE id=%s", (oid,))
        c.execute("UPDATE lots SET held=remaining WHERE id=%s", (lot["id"],))
        audit(c, u["id"], "refund.requested", oid)
    r = billing.merchant(
        "POST",
        "/payment/refund",
        json={
            "payment_id": o["provider_ref"],
            "description": "RS AI full package refund",
            "amount": f"{Decimal(o['amount_minor']) / 100:.2f}",
        },
    )
    if r.get("status") != 1:
        fail(
            502,
            "Provider did not confirm refund. Review in the merchant console; credits remain held.",
        )
    # Do not book a refund based on acceptance alone. Verify REFUNDED via retrieval.
    return {
        "ok": True,
        "message": "Refund submitted. Reconcile after provider settlement.",
    }


@router.get("/finance")
def finance(currency: Literal["LKR", "USD"] = "LKR", u=Depends(admin)):
    with pool().connection() as c:
        audit(c, u["id"], "finance.read", currency)
        where = " FROM journals WHERE currency=%s"
        measures = """COALESCE(sum(CASE WHEN credit LIKE 'income:%%' THEN amount_minor ELSE 0 END),0) AS sales,coalesce(sum(CASE WHEN debit='contra:refunds' THEN amount_minor ELSE 0 END),0) AS refunds,coalesce(sum(CASE WHEN debit LIKE 'expense:%%' THEN amount_minor ELSE 0 END),0) AS expenses,coalesce(sum(CASE WHEN debit IN ('expense:ai provider','expense:gpu','expense:gateway fees') THEN amount_minor ELSE 0 END),0) AS direct_cost"""
        periods = {}
        for key, unit in [
            ("today", "day"),
            ("month", "month"),
            ("year", "year"),
            ("all", None),
        ]:
            r = one(
                c,
                "SELECT "
                + measures
                + where
                + (" AND created_at>=date_trunc(%s,now())" if unit else ""),
                (currency, unit) if unit else (currency,),
            )
            r["revenue"] = r["sales"] - r["refunds"]
            r["gross_profit"] = r["revenue"] - r["direct_cost"]
            r["net_profit"] = r["revenue"] - r["expenses"]
            r["margin"] = (
                round(100 * r["net_profit"] / r["revenue"], 2) if r["revenue"] else None
            )
            periods[key] = r
        daily = allrows(
            c,
            "SELECT date_trunc('day',created_at) AS date,"
            + measures
            + where
            + " AND created_at>=current_date-29 GROUP BY 1 ORDER BY 1",
            (currency,),
        )
        monthly = allrows(
            c,
            "SELECT date_trunc('month',created_at) AS date,"
            + measures
            + where
            + " GROUP BY 1 ORDER BY 1",
            (currency,),
        )
        yearly = allrows(
            c,
            "SELECT date_trunc('year',created_at) AS date,"
            + measures
            + where
            + " GROUP BY 1 ORDER BY 1",
            (currency,),
        )
        by_service = allrows(
            c,
            """SELECT model_id,tool,provider,count(*) AS requests,sum(credits) AS credits,
                    sum(estimated_cost_minor) FILTER (WHERE currency=%s) AS estimated_cost,
                    sum(actual_cost_minor) FILTER (WHERE currency=%s) AS actual_cost,
                    count(*) FILTER (WHERE actual_cost_minor IS NULL OR currency!=%s
                        OR (revenue_estimates - %s::text) != '{}'::jsonb) AS unreconciled,
                    sum(coalesce((revenue_estimates->>%s)::numeric,0)) AS attributed_revenue
               FROM usage WHERE currency=%s OR jsonb_exists(revenue_estimates,%s)
               GROUP BY model_id,tool,provider ORDER BY requests DESC""",
            (currency,) * 7,
        )
        return {
            "currency": currency,
            "periods": periods,
            "daily": daily,
            "monthly": monthly,
            "yearly": yearly,
            "by_service": by_service,
            "users": one(c, "SELECT count(*) n FROM users WHERE NOT deleted")["n"],
            "categories": allrows(
                c,
                "SELECT category,debit,credit,sum(amount_minor) amount_minor FROM journals WHERE currency=%s GROUP BY category,debit,credit ORDER BY 4 DESC",
                (currency,),
            ),
            "payments": allrows(
                c,
                "SELECT status,count(*) n,sum(amount_minor) amount_minor FROM orders WHERE currency=%s GROUP BY status",
                (currency,),
            ),
            "outstanding_minor": one(
                c,
                "SELECT -coalesce(sum(signed_minor),0) AS n FROM ledger_lines WHERE currency=%s AND account='liability:payable'",
                (currency,),
            )["n"],
            "plans": allrows(
                c,
                """WITH sales AS (SELECT o.plan_id, sum(o.amount_minor) sales,sum(CASE WHEN status IN ('disputed','refunded') THEN amount_minor ELSE 0 END) refunds FROM orders o WHERE currency=%s AND paid_at IS NOT NULL GROUP BY plan_id), costs AS (SELECT o.plan_id,sum(CASE WHEN u.currency=o.currency THEN coalesce(u.actual_cost_minor,u.estimated_cost_minor,0)*f.units/nullif(j.quote,0) ELSE 0 END) attributed_cost, count(*) FILTER(WHERE u.actual_cost_minor IS NULL AND u.estimated_cost_minor IS NULL OR u.currency!=o.currency) unknown FROM funding f JOIN jobs j ON j.id=f.job_id JOIN lots l ON l.id=f.lot_id JOIN orders o ON l.order_id=o.id JOIN usage u ON u.job_id=j.id AND u.status='succeeded' WHERE o.currency=%s GROUP BY o.plan_id) SELECT sales.*,coalesce(costs.attributed_cost,0) attributed_cost,coalesce(unknown,0) unknown FROM sales LEFT JOIN costs USING(plan_id) ORDER BY sales DESC""",
                (currency, currency),
            ),
            "trial_balance": one(
                c,
                "SELECT coalesce(sum(signed_minor),0) n FROM ledger_lines WHERE currency=%s",
                (currency,),
            )["n"],
        }


@router.get("/records")
def records(
    q: str = Query("", max_length=120),
    category: str = Query("", max_length=80),
    currency: Literal["LKR", "USD"] = "LKR",
    page: int = Query(1, ge=1, le=100000),
    sort: Literal["newest", "largest", "oldest"] = "newest",
    export: Literal["csv", "pdf"] | None = None,
    u=Depends(admin),
):
    order = {
        "newest": "created_at DESC,id",
        "oldest": "created_at,id",
        "largest": "amount_minor DESC,id",
    }[sort]
    needle = "%" + q + "%"
    with pool().connection() as c:
        audit(c, u["id"], "ledger." + (export or "read"))
        rows = allrows(
            c,
            "SELECT id,user_id,reference,category,debit,credit,amount_minor,currency,created_at FROM journals WHERE currency=%s AND (category=%s OR %s='') AND (reference ILIKE %s OR id::text ILIKE %s OR user_id::text ILIKE %s OR category ILIKE %s) ORDER BY "
            + order
            + " LIMIT %s OFFSET %s",
            (
                currency,
                category,
                category,
                needle,
                needle,
                needle,
                needle,
                5000 if export else 50,
                (page - 1) * 50,
            ),
        )
    if not export:
        return rows
    if export == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(
            [
                "journal_id",
                "user_id",
                "reference",
                "category",
                "debit",
                "credit",
                "amount_minor",
                "currency",
                "timestamp_utc",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    (
                        "'" + v
                        if isinstance(v, str)
                        and v.lstrip().startswith(("=", "+", "-", "@"))
                        else v
                    )
                    for v in r.values()
                ]
            )
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="rs-ai-ledger.csv"'},
        )
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=landscape(A4))
    y = 550

    def heading():
        pdf.setFont("Helvetica-Bold", 15)
        pdf.drawString(30, 565, "RS AI / Financial journal")
        pdf.setFont("Helvetica", 8)
        pdf.drawString(
            30,
            545,
            f"{currency} | Posted entries | {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}",
        )
        return 525

    y = heading()
    for r in rows:
        if y < 35:
            pdf.showPage()
            y = heading()
        pdf.drawString(
            30,
            y,
            f"{r['created_at']:%Y-%m-%d}   {str(r['id'])[:13]}   {r['category']}   {r['debit']} / {r['credit']}   {currency} {r['amount_minor'] / 100:,.2f}",
        )
        y -= 16
    pdf.save()
    return Response(
        buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="rs-ai-journal.pdf"'},
    )


@router.get("/system")
def system(u=Depends(admin)):
    with pool().connection() as c:
        audit(c, u["id"], "system.read")
        return {
            "database": "online",
            "workers": allrows(
                c,
                "SELECT id,last_seen,last_seen>now()-interval '12 minutes' AS online FROM worker_status ORDER BY last_seen DESC LIMIT 20",
            ),
            "queue": allrows(c, "SELECT status,count(*) n FROM jobs GROUP BY status"),
            "models": allrows(
                c, "SELECT id,provider,health,checked_at FROM models ORDER BY priority"
            ),
            "audit": allrows(c, "SELECT * FROM audit ORDER BY id DESC LIMIT 100"),
            "usage": allrows(c, "SELECT * FROM usage ORDER BY id DESC LIMIT 100"),
            "errors": allrows(
                c,
                "SELECT id,tool,error,finished_at FROM jobs WHERE status='failed' ORDER BY finished_at DESC LIMIT 50",
            ),
        }


@router.get("/users/{uid}/detail")
def user_detail(uid: UUID, u=Depends(admin)):
    from .auth import balance

    with pool().connection() as c:
        if not one(c, "SELECT id FROM users WHERE id=%s", (uid,)):
            fail(404, "Unknown user.")
        audit(c, u["id"], "account.review", uid)
        return {
            "balance": balance(c, uid),
            "subscriptions": allrows(
                c,
                "SELECT s.id,o.name,s.start_at,s.end_at,s.revoked,s.reminders FROM subscriptions s JOIN orders o ON o.id=s.order_id WHERE s.user_id=%s ORDER BY start_at DESC LIMIT 30",
                (uid,),
            ),
            "jobs": allrows(
                c,
                "SELECT id,tool,status,created_at FROM jobs WHERE user_id=%s ORDER BY created_at DESC LIMIT 25",
                (uid,),
            ),
            "credits": allrows(
                c,
                "SELECT kind,delta,created_at FROM credit_events WHERE user_id=%s ORDER BY id DESC LIMIT 25",
                (uid,),
            ),
        }


@router.post("/subscriptions/{sid}/reminders")
def subscription_reminders(sid: UUID, p: Availability, u=Depends(admin)):
    with pool().connection() as c:
        if not c.execute(
            "UPDATE subscriptions SET reminders=%s WHERE id=%s AND NOT revoked AND end_at>now()",
            (p.enabled, sid),
        ).rowcount:
            fail(409, "No eligible subscription term.")
        audit(c, u["id"], "subscription.reminders", sid)
    return {"ok": True}


@router.post("/models/{mid}/retire")
def retire(mid: str, u=Depends(admin)):
    with pool().connection() as c:
        if not c.execute("DELETE FROM models WHERE id=%s", (mid,)).rowcount:
            fail(404, "Unknown model.")
        audit(c, u["id"], "model.retire", mid)
    return {"ok": True}
