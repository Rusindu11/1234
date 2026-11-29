"""Durable queue. Lost leases FAIL without resubmitting a billable provider request."""

import logging, time, socket
from psycopg.types.json import Jsonb
from . import gateway
from .db import allrows, one, pool, ready
from .jobs import finish_holds

log = logging.getLogger("rsai.worker")


def settle(job, attempts, result, error):
    with pool().connection() as c:
        user = one(
            c,
            "SELECT suspended,deleted FROM users WHERE id=%s FOR UPDATE",
            (job["user_id"],),
        )
        j = one(c, "SELECT * FROM jobs WHERE id=%s FOR UPDATE", (job["id"],))
        if j["status"] not in ("queued", "running"):
            c.execute(
                "UPDATE usage SET status='not delivered' WHERE job_id=%s AND status='running'",
                (j["id"],),
            )
            return
        if user["suspended"] or user["deleted"]:
            result = None
            error = "Account unavailable."
        if (
            result
            and result.data
            and one(
                c,
                "SELECT coalesce(sum(octet_length(bytes)),0) n FROM files WHERE user_id=%s",
                (j["user_id"],),
            )["n"]
            + len(result.data)
            > 128 * 1024 * 1024
        ):
            result = None
            error = "Output exceeds the workspace storage quota."
        success = result is not None
        revenue = finish_holds(c, j, success)
        file_id = None
        if success:
            if result.data is not None:
                file_id = one(
                    c,
                    "INSERT INTO files(user_id,name,mime,bytes)VALUES(%s,%s,%s,%s)RETURNING id",
                    (j["user_id"], result.name, result.mime, result.data),
                )["id"]
            c.execute(
                "INSERT INTO messages(thread_id,role,content,file_id)VALUES(%s,'assistant',%s,%s)",
                (j["thread_id"], result.text, file_id),
            )
            c.execute(
                "UPDATE threads SET updated_at=now() WHERE id=%s", (j["thread_id"],)
            )
        c.execute(
            "UPDATE jobs SET status=%s,error=%s,finished_at=now() WHERE id=%s",
            ("succeeded" if success else "failed", None if success else error, j["id"]),
        )
        for i, (m, status, usage_id) in enumerate(attempts):
            last = success and i == len(attempts) - 1
            c.execute(
                "UPDATE usage SET status=%s,quantity=%s,unit=%s,credits=%s,estimated_cost_minor=%s,revenue_estimates=%s WHERE id=%s",
                (
                    status if success or status != "succeeded" else "not delivered",
                    result.quantity if last else 0,
                    result.unit if last else "unknown",
                    j["quote"] if last else 0,
                    m["estimate_minor"] if status == "succeeded" else None,
                    Jsonb(revenue if last else {}),
                    usage_id,
                ),
            )
            c.execute(
                "UPDATE models SET health=%s,checked_at=now() WHERE id=%s",
                ("online" if status == "succeeded" else "degraded", m["id"]),
            )
        c.execute(
            "UPDATE usage SET status='outcome unknown' WHERE job_id=%s AND status='running'",
            (j["id"],),
        )
        c.execute(
            "INSERT INTO notices(user_id,title,body,ref)VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (
                j["user_id"],
                "Creation ready" if success else "Request unsuccessful",
                f"{j['tool'].capitalize()} finished. {j['quote']} credits used."
                if success
                else "Your reserved credits have been released.",
                "job:" + str(j["id"]),
            ),
        )


def work_once():
    with pool().connection() as c:
        j = one(
            c,
            "UPDATE jobs SET status='running',started_at=now() WHERE id=(SELECT id FROM jobs WHERE status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *",
        )
        if not j:
            return False
        history = allrows(
            c,
            "SELECT role,left(content,2000) AS content FROM (SELECT id,role,content FROM messages WHERE thread_id=%s ORDER BY id DESC OFFSET 1 LIMIT 6) m ORDER BY id",
            (j["thread_id"],),
        )
        file = (
            one(
                c,
                "SELECT name,mime,bytes FROM files WHERE id=%s",
                (j["attachment_id"],),
            )
            if j["attachment_id"]
            else None
        )
    attempts = []
    result = None
    error = "No provider returned a usable result."
    for m in j["route"]:
        # Persist the attempt before crossing the network boundary. Crashes leave
        # an explicit unknown-cost record for provider invoice reconciliation.
        with pool().connection() as c:
            state = one(c, "SELECT status FROM jobs WHERE id=%s FOR UPDATE", (j["id"],))
            if state["status"] != "running":
                return True
            usage_id = one(
                c,
                "INSERT INTO usage(job_id,user_id,model_id,provider,tool,status,quantity,unit,currency)VALUES(%s,%s,%s,%s,%s,'running',0,'unknown',%s)RETURNING id",
                (
                    j["id"],
                    j["user_id"],
                    m["id"],
                    m["provider"],
                    j["tool"],
                    m["currency"],
                ),
            )["id"]
        try:
            result = gateway.run_model(m, j["tool"], j["prompt"], history, file)
            attempts.append((m, "succeeded", usage_id))
            break
        except Exception as e:
            attempts.append((m, "failed", usage_id))
            error = (
                str(e)
                if isinstance(e, gateway.ProviderError)
                else "Could not reach the provider or read its response."
            )
            log.warning(
                "Provider attempt failed: job=%s model=%s class=%s",
                j["id"],
                m["id"],
                type(e).__name__,
            )
            if isinstance(e, gateway.Rejected) or j["tool"] not in gateway.TEXT:
                break
    settle(j, attempts, result, error)
    return True


def maintenance():
    with pool().connection() as c:
        c.execute(
            "INSERT INTO worker_status(id)VALUES(%s)ON CONFLICT(id) DO UPDATE SET last_seen=now()",
            (socket.gethostname(),),
        )
        stale = allrows(
            c,
            "SELECT * FROM jobs WHERE (status='running' AND started_at<now()-interval '12 minutes') OR (status='queued' AND created_at<now()-interval '30 minutes') LIMIT 50",
        )
        c.execute("DELETE FROM sessions WHERE expires_at<now()")
        c.execute("DELETE FROM rate_buckets WHERE ends_at<now()")
        c.execute(
            "UPDATE orders SET status='cancelled' WHERE status='pending' AND created_at<now()-interval '1 day'"
        )
        c.execute(
            """INSERT INTO notices(user_id,title,body,ref) SELECT s.user_id,'Renew your workspace',o.name||' ends within three days. Renew from Credits & plans.', 'renew:'||s.id::text FROM subscriptions s JOIN orders o ON o.id=s.order_id WHERE NOT revoked AND reminders AND end_at BETWEEN now() AND now()+interval '3 days' ON CONFLICT DO NOTHING"""
        )
    expire_lots()
    for j in stale:
        settle(j, [], None, "The worker lease expired. Reserved credits were released.")


def expire_lots():
    with pool().connection() as c:
        keys = allrows(
            c,
            "SELECT id,user_id FROM lots WHERE expires_at<=now() AND remaining>held ORDER BY expires_at LIMIT 100",
        )
    for row in keys:
        with pool().connection() as c:
            one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (row["user_id"],))
            lot = one(
                c,
                "SELECT * FROM lots WHERE id=%s AND expires_at<=now() FOR UPDATE",
                (row["id"],),
            )
            n = lot["remaining"] - lot["held"]
            if n:
                c.execute("UPDATE lots SET remaining=held WHERE id=%s", (row["id"],))
                c.execute(
                    "INSERT INTO credit_events(user_id,ref,kind,delta)VALUES(%s,%s,'Credit expiry',%s)",
                    (row["user_id"], f"expiry:{lot['id']}:{lot['remaining']}", -n),
                )


def health():
    with pool().connection() as c:
        models = allrows(c, "SELECT * FROM models WHERE enabled")
    for p in {m["provider"] for m in models}:
        configured = bool(gateway.endpoint(p))
        available = None
        if configured:
            try:
                with gateway.client(p) as h:
                    if p == "search":
                        gateway.fetch(h, "GET", "healthz", raw=True, timeout=4)
                        available = True
                    else:
                        available = {
                            a["id"]
                            for a in gateway.fetch(
                                h, "GET", "models", timeout=5, limit=2 * 1024 * 1024
                            )["data"]
                        }
            except Exception:
                available = False
        with pool().connection() as c:
            for m in (m for m in models if m["provider"] == p):
                state = (
                    "not configured"
                    if not configured
                    else "offline"
                    if available is False
                    else "online"
                    if available is True or m["engine"] in (available or set())
                    else "not listed"
                )
                c.execute(
                    "UPDATE models SET health=%s,checked_at=now() WHERE id=%s",
                    (state, m["id"]),
                )


def main():
    logging.basicConfig(level=logging.INFO)
    ready()
    last = 0
    while True:
        try:
            if time.monotonic() - last > 60:
                maintenance()
                health()
                last = time.monotonic()
            if not work_once():
                time.sleep(0.5)
        except KeyboardInterrupt:
            return
        except Exception:
            log.exception("Worker loop interrupted")
            time.sleep(2)


if __name__ == "__main__":
    main()
