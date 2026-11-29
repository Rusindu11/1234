"""One PostgreSQL source of truth for HTTP handlers, workers and maintenance."""

import hashlib, json, os, threading
from pathlib import Path
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

_pool = None
_mutex = threading.Lock()
ROOT = Path(__file__).resolve().parents[1]


def pool():
    global _pool
    with _mutex:
        if _pool is None:
            _pool = ConnectionPool(
                os.environ["DATABASE_URL"],
                min_size=1,
                max_size=int(os.getenv("DB_POOL_SIZE", "12")),
                timeout=10,
                kwargs={"row_factory": dict_row},
                open=True,
            )
    return _pool


def one(c, sql, args=()):
    return c.execute(sql, args).fetchone()


def allrows(c, sql, args=()):
    return c.execute(sql, args).fetchall()


def audit(c, uid, action, ref=""):
    c.execute(
        "INSERT INTO audit(user_id,action,reference) VALUES (%s,%s,%s)",
        (uid, action, str(ref)[:200]),
    )


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


def ready():
    if os.getenv("AUTO_MIGRATE", "1") == "1":
        return migrate()
    with pool().connection() as c:
        applied = {
            r["name"]: r["checksum"]
            for r in allrows(c, "SELECT * FROM schema_migrations")
        }
        if any(
            applied.get(p.name) != digest(p.read_text())
            for p in (ROOT / "migrations").glob("*.sql")
        ):
            raise RuntimeError("Run the deployment migration job first.")


def migrate():
    with pool().connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(727301)")
        c.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations(name text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            content = path.read_text()
            old = one(
                c, "SELECT checksum FROM schema_migrations WHERE name=%s", (path.name,)
            )
            if old and old["checksum"] != digest(content):
                raise RuntimeError("Applied migration changed: " + path.name)
            if not old:
                c.execute(content)
                c.execute(
                    "INSERT INTO schema_migrations(name,checksum) VALUES (%s,%s)",
                    (path.name, digest(content)),
                )
        if not one(c, "SELECT key FROM settings WHERE key='installation'"):
            config = json.loads((ROOT / "catalog.json").read_text())
            for key, value in config["settings"].items():
                c.execute("INSERT INTO settings VALUES (%s,%s)", (key, Jsonb(value)))
            for tool in config["features"]:
                c.execute("INSERT INTO features(id) VALUES (%s)", (tool,))
            for m in config["models"]:
                c.execute(
                    "INSERT INTO models(id,name,provider,engine,tools,credits,priority,premium,estimate_minor) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    tuple(m),
                )
            for p in config["plans"]:
                c.execute(
                    "INSERT INTO plans(id,name,interval,months,price_minor,currency,credits,daily_limit) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    tuple(p),
                )
            c.execute("INSERT INTO settings VALUES('installation','1')")


if __name__ == "__main__":
    migrate()
