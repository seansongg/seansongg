"""SQLite store for jobs and usage events.

usage_events is shaped to load straight into a cost dashboard (e.g. a Postgres table of the
same name): one row per finished generation with provider, model, seconds and cost.
"""
import json
import sqlite3
import uuid
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
create table if not exists jobs (
  id text primary key,
  created_at text not null,
  updated_at text not null,
  task_type text not null,
  provider text not null,
  model text,
  status text not null,            -- queued, running, succeeded, failed, cancelled
  progress real default 0,
  params text default '{}',
  inputs text default '{}',
  provider_task_id text,
  output_path text,
  error text,
  est_seconds real,
  est_credits real,
  est_usd real,
  user_name text,
  project_code text
);
create table if not exists usage_events (
  event_id text primary key,
  created_at text not null,
  job_id text not null,
  user_name text,
  project_code text,
  provider text,
  model text,
  task_type text,
  output_seconds real,
  credits real,
  cost_usd real,
  status text
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


# Columns added after the first release; init() adds any that an older database lacks.
LATER_COLUMNS = {
    "review_status": "text default 'draft'",   # draft, review, approved, rejected
    "starred": "integer default 0",
    "note": "text",
    "group_id": "text",                        # takes made together share a group
    "take": "integer",
    "parent_id": "text",                       # continued from / edited from / delivered from
}


def init() -> None:
    with conn() as c:
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute("pragma table_info(jobs)")}
        for col, ddl in LATER_COLUMNS.items():
            if col not in have:
                c.execute(f"alter table jobs add column {col} {ddl}")


def _row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    d["params"] = json.loads(d.get("params") or "{}")
    d["inputs"] = json.loads(d.get("inputs") or "{}")
    return d


def project_code(code) -> str:
    """One spelling per project: "spring-26", "SPRING-26 " and "SPRING 26" were three projects, so a project's
    budget was bypassed by typing its code differently (2026-12-11)."""
    import re
    return re.sub(r"[\s_]+", "-", str(code or "").strip()).upper()[:40]


def create_job(**f) -> dict:
    # the signed-in person, so the per-person budget applies: almost every job was created with no name, so the
    # person limit never counted them; and a typed name used to win, so anyone over their limit could type a new one
    # (2026-12-11). Signed in, the typed name is ignored.
    from . import egress
    if egress.current_user():
        f["user_name"] = egress.current_user()
    elif not f.get("user_name"):
        f["user_name"] = None
    jid = "job_" + uuid.uuid4().hex[:12]
    t = now()
    with conn() as c:
        c.execute(
            """insert into jobs (id, created_at, updated_at, task_type, provider, model, status,
               params, inputs, est_seconds, est_credits, est_usd, user_name, project_code)
               values (?,?,?,?,?,?, 'queued', ?,?,?,?,?,?,?)""",
            (jid, t, t, f["task_type"], f["provider"], f.get("model"),
             json.dumps(f.get("params", {})), json.dumps(f.get("inputs", {})),
             f.get("est_seconds"), f.get("est_credits"), f.get("est_usd"),
             f.get("user_name"), project_code(f.get("project_code")) or None),
        )
        extra = {k: f[k] for k in ("group_id", "take", "parent_id") if f.get(k) is not None}
        if extra:
            c.execute(f"update jobs set {', '.join(k + '=?' for k in extra)} where id=?", (*extra.values(), jid))
    return get_job(jid)


def get_job(jid: str) -> dict | None:
    with conn() as c:
        return _row(c.execute("select * from jobs where id=?", (jid,)).fetchone())


def list_jobs(limit: int = 50, before: str | None = None, q: str | None = None) -> list[dict]:
    """The newest jobs, or (before = a job id) the ones made before that job: older work used to vanish from the
    library past the newest 50 (2026-12-11). q finds words in the prompt, the project code or the id."""
    where, args = [], []
    with conn() as c:
        if before:
            ref = c.execute("select created_at, rowid from jobs where id=?", (before,)).fetchone()
            if not ref:
                return []
            where.append("(created_at < ? or (created_at = ? and rowid < ?))")
            args += [ref[0], ref[0], ref[1]]
        esc = lambda w: "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        for word in (q or "").split()[:6]:
            # params are stored as ASCII JSON: Korean words are searched in the same escaped form
            where.append("(params like ? escape '\\' or project_code like ? escape '\\' or id like ? escape '\\')")
            args += [esc(json.dumps(word)[1:-1]), esc(word), esc(word)]
        sql = "select * from jobs" + (" where " + " and ".join(where) if where else "") + " order by created_at desc, rowid desc limit ?"
        rows = c.execute(sql, (*args, limit)).fetchall()
    return [_row(r) for r in rows]


def project_codes() -> list[str]:
    with conn() as c:
        return [r[0] for r in c.execute("select distinct project_code from jobs where project_code is not null and "
                                        "project_code != '' order by project_code").fetchall()]


def jobs_in(statuses: tuple[str, ...]) -> list[dict]:
    q = ",".join("?" * len(statuses))
    with conn() as c:
        rows = c.execute(f"select * from jobs where status in ({q}) order by created_at", statuses).fetchall()
    return [_row(r) for r in rows]


def update_job(jid: str, **f) -> None:
    if not f:
        return
    f["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in f)
    with conn() as c:
        c.execute(f"update jobs set {cols} where id=?", (*f.values(), jid))


def add_usage(job: dict, credits: float | None, cost_usd: float | None, status: str) -> None:
    with conn() as c:
        c.execute(
            """insert into usage_events values (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("evt_" + uuid.uuid4().hex[:12], now(), job["id"], job.get("user_name"),
             job.get("project_code"), job["provider"], job.get("model"), job["task_type"],
             job.get("est_seconds"), credits, cost_usd, status),
        )


def usage_rows() -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute("select * from usage_events order by created_at desc").fetchall()]
