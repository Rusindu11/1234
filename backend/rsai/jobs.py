import re
from pathlib import Path
from uuid import UUID
from fastapi import APIRouter, Depends, File, Response, UploadFile
from pydantic import Field
from psycopg.types.json import Jsonb
from .auth import Input, active_sub, current, fail, key_header, throttle
from .db import allrows, digest, one, pool
from .gateway import TEXT, Rejected, configured, safe_image

router = APIRouter(prefix="/api")


class JobRequest(Input):
    tool: str = Field(pattern=r"^[a-z]{2,16}$")
    prompt: str = Field(min_length=1, max_length=12000)
    model_id: str | None = Field(default=None, max_length=80)
    thread_id: UUID | None = None
    attachment_id: UUID | None = None


class ThreadEdit(Input):
    saved: bool


def api_job(j):
    return {
        k: j[k]
        for k in ("id", "thread_id", "tool", "status", "quote", "error", "created_at")
    }


def reserve(c, uid, jid, amount):
    # All callers hold the user's row lock. Spend earliest-expiring lots first.
    for lot in allrows(
        c,
        "SELECT * FROM lots WHERE user_id=%s AND remaining>held AND start_at<=now() AND (expires_at IS NULL OR expires_at>now()) ORDER BY expires_at NULLS LAST,id FOR UPDATE",
        (uid,),
    ):
        take = min(amount, lot["remaining"] - lot["held"])
        if take:
            c.execute("UPDATE lots SET held=held+%s WHERE id=%s", (take, lot["id"]))
            c.execute("INSERT INTO holds VALUES(%s,%s,%s)", (jid, lot["id"], take))
            amount -= take
        if not amount:
            return
    if amount:
        fail(402, "Not enough available credits. Choose another model or add credits.")


def finish_holds(c, job, success):
    estimates = {}
    for h in allrows(
        c,
        "SELECT h.*,l.original,o.amount_minor,o.currency FROM holds h JOIN lots l ON l.id=h.lot_id LEFT JOIN orders o ON o.id=l.order_id WHERE job_id=%s",
        (job["id"],),
    ):
        n = h["units"]
        c.execute(
            "UPDATE lots SET held=held-%s,remaining=remaining-%s WHERE id=%s",
            (n, n if success else 0, h["lot_id"]),
        )
        if success:
            c.execute(
                "INSERT INTO funding VALUES(%s,%s,%s,%s,%s)",
                (
                    job["id"],
                    h["lot_id"],
                    n,
                    round((h["amount_minor"] or 0) * n / h["original"], 4),
                    h["currency"] or "LKR",
                ),
            )
        if success and h["amount_minor"]:
            estimates[h["currency"]] = round(
                estimates.get(h["currency"], 0) + h["amount_minor"] * n / h["original"],
                4,
            )
    c.execute("DELETE FROM holds WHERE job_id=%s", (job["id"],))
    if success:
        c.execute(
            "INSERT INTO credit_events(user_id,ref,kind,delta)VALUES(%s,%s,%s,%s)",
            (job["user_id"], "job:" + str(job["id"]), job["tool"], -job["quote"]),
        )
    return estimates


@router.post("/jobs", status_code=202)
def enqueue(p: JobRequest, u=Depends(current), key=Depends(key_header)):
    uid = u["id"]
    throttle("generate:" + str(uid), 25, 60)
    finger = digest(p.model_dump_json())
    if not p.prompt.strip():
        fail(422, "Write a prompt before sending.")
    with pool().connection() as c:
        user = one(c, "SELECT suspended FROM users WHERE id=%s FOR UPDATE", (uid,))
        if user["suspended"]:
            fail(403, "Account suspended.")
        old = one(c, "SELECT * FROM jobs WHERE user_id=%s AND idem=%s", (uid, key))
        if old:
            if old["fingerprint"] != finger:
                fail(409, "This request key was already used for different input.")
            return api_job(old)
        if not one(c, "SELECT id FROM features WHERE id=%s AND enabled", (p.tool,)):
            fail(404, "This tool is disabled or unknown.")
        sub = active_sub(c, uid)
        limit = (
            sub["daily_limit"]
            if sub
            else one(c, "SELECT value FROM settings WHERE key='free_daily_limit'")[
                "value"
            ]
        )
        if sub and sub["tools"] and p.tool not in sub["tools"]:
            fail(403, "This feature is not included in your plan.")
        if (
            one(
                c,
                "SELECT count(*) n FROM jobs WHERE user_id=%s AND created_at>=date_trunc('day',now())",
                (uid,),
            )["n"]
            >= limit
        ):
            fail(429, "Your daily operation limit has been reached.")
        active = one(
            c,
            "SELECT count(*) n FROM jobs WHERE user_id=%s AND status IN('queued','running')",
            (uid,),
        )["n"]
        if active >= 3:
            fail(429, "Wait for one of your current jobs to finish.")
        models = allrows(
            c,
            "SELECT * FROM models WHERE enabled AND %s=ANY(tools) ORDER BY priority,id",
            (p.tool,),
        )
        routes = []
        for m in models:
            if u.get("is_guest") and m["provider"] not in (
                "compatible",
                "ollama",
                "search",
            ):
                continue
            if (
                m["health"] in ("offline", "not listed")
                or not configured(m, p.tool)
                or (m["premium"] and not sub)
                or (sub and sub["models"] and m["id"] not in sub["models"])
            ):
                continue
            routes.append(
                {
                    k: (float(m[k]) if k == "estimate_minor" and m[k] != None else m[k])
                    for k in (
                        "id",
                        "name",
                        "provider",
                        "engine",
                        "credits",
                        "estimate_minor",
                        "currency",
                    )
                }
            )
        if p.model_id:
            if p.model_id not in {m["id"] for m in routes}:
                fail(
                    409,
                    "Selected model is not configured or not included in your plan.",
                )
            routes.sort(key=lambda m: m["id"] != p.model_id)
        if not routes:
            fail(
                503,
                "No configured model is available for this tool and account. Check provider setup and plan access.",
            )
        f = (
            one(
                c,
                "SELECT id,mime FROM files WHERE id=%s AND user_id=%s",
                (p.attachment_id, uid),
            )
            if p.attachment_id
            else None
        )
        if p.attachment_id and not f:
            fail(404, "Attachment not found.")
        mime = f["mime"] if f else ""
        if p.tool in ("pdf", "file") and mime not in (
            {"application/pdf"}
            if p.tool == "pdf"
            else {"text/plain", "text/csv", "application/pdf"}
        ):
            fail(422, "Attach a supported document first.")
        if p.tool in ("voice", "transcribe") and not mime.startswith("audio/"):
            fail(422, "Attach an MP3 or WAV recording.")
        if p.tool == "vision" and not mime.startswith("image/"):
            fail(422, "Attach an image first.")
        if f and p.tool not in TEXT | {"vision", "transcribe", "voice"}:
            fail(422, "This tool does not accept attachments.")
        if p.thread_id:
            t = one(
                c,
                "SELECT * FROM threads WHERE id=%s AND user_id=%s",
                (p.thread_id, uid),
            )
            if not t or t["tool"] != p.tool:
                fail(404, "Conversation not found for this tool.")
            if one(
                c,
                "SELECT id FROM jobs WHERE thread_id=%s AND status IN ('queued','running')",
                (t["id"],),
            ):
                fail(409, "This conversation is already processing a request.")
        else:
            t = one(
                c,
                "INSERT INTO threads(user_id,title,tool)VALUES(%s,%s,%s)RETURNING id",
                (uid, p.prompt.strip()[:80], p.tool),
            )
        j = one(
            c,
            "INSERT INTO jobs(user_id,thread_id,idem,fingerprint,tool,prompt,attachment_id,route,quote)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (
                uid,
                t["id"],
                key,
                finger,
                p.tool,
                p.prompt,
                p.attachment_id,
                Jsonb(routes),
                routes[0]["credits"],
            ),
        )
        reserve(c, uid, j["id"], j["quote"])
        c.execute(
            "INSERT INTO messages(thread_id,role,content)VALUES(%s,'user',%s)",
            (t["id"], p.prompt),
        )
        c.execute("UPDATE threads SET updated_at=now() WHERE id=%s", (t["id"],))
        return api_job(j)


@router.get("/jobs/{jid}")
def get_job(jid: UUID, u=Depends(current)):
    with pool().connection() as c:
        j = one(c, "SELECT * FROM jobs WHERE id=%s AND user_id=%s", (jid, u["id"]))
        if not j:
            fail(404, "Job not found.")
        return api_job(j)


@router.get("/threads")
def threads(u=Depends(current)):
    with pool().connection() as c:
        return allrows(
            c,
            "SELECT id,title,tool,saved,updated_at FROM threads WHERE user_id=%s ORDER BY updated_at DESC LIMIT 200",
            (u["id"],),
        )


@router.get("/threads/{tid}")
def thread(tid: UUID, u=Depends(current)):
    with pool().connection() as c:
        t = one(c, "SELECT * FROM threads WHERE id=%s AND user_id=%s", (tid, u["id"]))
        if not t:
            fail(404, "Conversation not found.")
        return {
            **t,
            "messages": allrows(
                c,
                "SELECT m.id,m.role,m.content,m.file_id,f.mime,f.name AS file_name FROM messages m LEFT JOIN files f ON f.id=m.file_id WHERE thread_id=%s ORDER BY m.id",
                (tid,),
            ),
            "jobs": [
                api_job(j)
                for j in allrows(
                    c,
                    "SELECT * FROM jobs WHERE thread_id=%s ORDER BY created_at DESC LIMIT 1",
                    (tid,),
                )
            ],
        }


@router.post("/threads/{tid}")
def edit_thread(tid: UUID, p: ThreadEdit, u=Depends(current)):
    with pool().connection() as c:
        if not c.execute(
            "UPDATE threads SET saved=%s WHERE id=%s AND user_id=%s",
            (p.saved, tid, u["id"]),
        ).rowcount:
            fail(404, "Conversation not found.")
    return {"ok": True}


@router.post("/files", status_code=201)
def upload(file: UploadFile = File(...), u=Depends(current)):
    uid = u["id"]
    throttle("upload:" + str(uid), 12, 600)
    b = file.file.read(8 * 1024 * 1024 + 1)
    name = re.sub(r"[^\w .-]", "_", Path(file.filename or "file").name)[:100]
    if not b or len(b) > 8 * 1024 * 1024:
        fail(413, "Upload a non-empty file under 8 MB.")
    if b.startswith(b"%PDF-"):
        mime = "application/pdf"
    elif b.startswith(b"RIFF") and b[8:12] == b"WAVE":
        mime = "audio/wav"
    elif b.startswith(b"ID3") or b[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        mime = "audio/mpeg"
    elif b.startswith((b"\xff\xd8", b"\x89PNG", b"RIFF")):
        try:
            b = safe_image(b)
        except Rejected as e:
            fail(422, str(e))
        mime = "image/jpeg"
        name = Path(name).stem + ".jpg"
    elif name.lower().endswith((".txt", ".md", ".csv", ".json", ".py", ".ts", ".js")):
        try:
            b.decode("utf-8-sig")
        except UnicodeError:
            fail(422, "Text files must use UTF-8.")
        if b"\x00" in b:
            fail(422, "Binary data is not a text file.")
        mime = "text/csv" if name.lower().endswith(".csv") else "text/plain"
    else:
        fail(415, "Supported uploads: PDF, text, CSV, JPEG, PNG, WebP, WAV, MP3.")
    with pool().connection() as c:
        one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,))
        size = one(
            c,
            "SELECT coalesce(sum(octet_length(bytes)),0) n FROM files WHERE user_id=%s",
            (uid,),
        )["n"]
        if size + len(b) > 128 * 1024 * 1024:
            fail(413, "Workspace file quota reached.")
        return one(
            c,
            "INSERT INTO files(user_id,name,mime,bytes) VALUES(%s,%s,%s,%s)RETURNING id,name,mime",
            (uid, name, mime, b),
        )


@router.get("/files/{fid}")
def download(fid: UUID, u=Depends(current)):
    from urllib.parse import quote

    with pool().connection() as c:
        f = one(
            c,
            "SELECT name,mime,bytes FROM files WHERE id=%s AND user_id=%s",
            (fid, u["id"]),
        )
        if not f:
            fail(404, "File not found.")
        return Response(
            bytes(f["bytes"]),
            media_type=f["mime"],
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f['name'])}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private,no-store",
            },
        )
