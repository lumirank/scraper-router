from datetime import UTC, datetime, timedelta

from sqlalchemy import Integer, case, func, select, text, true
from sqlalchemy.orm import Session

from db.models import (
    CALL_ACTIVE_STATUSES,
    ApiKey,
    FirecrawlCall,
    FirecrawlKey,
    Worker,
)

# Bucket edges start here, so the same window always gives the same buckets
_BUCKET_ORIGIN = datetime(2000, 1, 1, tzinfo=UTC)
# Who served a call; none when nobody gave a reply
_SERVED_BY = ("worker", "self_hosted", "firecrawl_api", "none")


def call_stats(session: Session, since: datetime, bucket: timedelta) -> dict:
    """Counts and times of ended calls that started at or after since.

    Plus the calls queued and running now."""
    ended = FirecrawlCall.status.not_in(CALL_ACTIVE_STATUSES)
    in_window = (FirecrawlCall.started_at >= since) & ended
    passed = FirecrawlCall.status_code < 400
    served = func.coalesce(FirecrawlCall.served_by, "none")
    # Run time after the queue: workers, self-hosted, and the key pool
    process_ms = func.greatest(FirecrawlCall.duration_ms - FirecrawlCall.queued_ms, 0)

    totals = session.execute(
        select(
            func.count(),
            func.count().filter(passed),
            func.coalesce(func.sum(FirecrawlCall.retries), 0),
            func.count().filter(FirecrawlCall.retries > 0),
            func.avg(FirecrawlCall.queued_ms),
            func.percentile_cont(0.95).within_group(FirecrawlCall.queued_ms),
            func.avg(FirecrawlCall.duration_ms),
            func.percentile_cont(0.95).within_group(FirecrawlCall.duration_ms),
        ).where(in_window)
    ).one()
    processed, ok, retries, retried, q_avg, q_p95, d_avg, d_p95 = totals

    by_server = {name: {"passed": 0, "failed": 0} for name in _SERVED_BY}
    for name, is_ok, count in session.execute(
        select(served, passed, func.count()).where(in_window).group_by(served, passed)
    ):
        by_server[name]["passed" if is_ok else "failed"] += count

    start = func.date_bin(bucket, FirecrawlCall.started_at, _BUCKET_ORIGIN)
    rows = session.execute(
        select(
            start,
            func.count().filter(passed),
            func.count().filter(~passed),
            *(
                func.sum(case((served == name, 1), else_=0).cast(Integer))
                for name in _SERVED_BY
            ),
            func.avg(FirecrawlCall.queued_ms),
            func.avg(process_ms),
        )
        .where(in_window)
        .group_by(start)
    )
    filled = {row[0]: row[1:] for row in rows}
    series = []
    edge = _BUCKET_ORIGIN + ((since - _BUCKET_ORIGIN) // bucket) * bucket
    now = datetime.now(UTC)
    while edge <= now:
        counts = filled.get(edge, (0,) * (4 + len(_SERVED_BY)))
        served_counts = counts[2 : 2 + len(_SERVED_BY)]
        series.append(
            {
                "start": edge,
                "passed": counts[0],
                "failed": counts[1],
                **dict(zip(_SERVED_BY, served_counts, strict=True)),
                "queued_ms_avg": round(counts[-2] or 0),
                "process_ms_avg": round(counts[-1] or 0),
            }
        )
        edge += bucket

    workers: dict[str, dict] = {}
    for name, outcome, count in session.execute(
        text(
            "SELECT a->>'name', a->>'outcome', count(*) "
            "FROM firecrawl_calls, jsonb_array_elements(worker_attempts) a "
            "WHERE started_at >= :since AND status IN ('completed', 'failed') "
            "GROUP BY 1, 2"
        ),
        {"since": since},
    ):
        worker = workers.setdefault(name, {"name": name, "passed": 0, "failed": 0})
        worker["passed" if outcome == "ok" else "failed"] += count
        # rejected, timeout, disconnected: also counted by kind
        if outcome not in ("ok", "failed"):
            worker[outcome] = worker.get(outcome, 0) + count

    now_counts = dict(
        session.execute(
            select(FirecrawlCall.status, func.count())
            .where(FirecrawlCall.status.in_(CALL_ACTIVE_STATUSES))
            .group_by(FirecrawlCall.status)
        ).all()
    )
    return {
        "running": now_counts.get("running", 0),
        "queued": now_counts.get("queued", 0),
        "processed": processed,
        "passed": ok,
        "failed": processed - ok,
        "retries": retries,
        "retried_calls": retried,
        "queued_ms_avg": round(q_avg or 0),
        "queued_ms_p95": round(q_p95 or 0),
        "duration_ms_avg": round(d_avg or 0),
        "duration_ms_p95": round(d_p95 or 0),
        "served_by": by_server,
        "series": series,
        "workers": sorted(workers.values(), key=lambda w: w["name"]),
    }


def call_counts(session: Session, since: datetime | None = None) -> dict:
    """Calls per client key, per server, and per pool key, by status.

    queued and running: now; completed and failed: calls that started at or
    after since, or every call when since is None. A call counts under the
    last server it ran on: a worker, self_hosted, or firecrawl_api; waiting
    while queued for a worker; none for old rows with no stage."""
    status = FirecrawlCall.status
    in_window = FirecrawlCall.started_at >= since if since else true()
    counts = (
        func.count().filter(status == "queued"),
        func.count().filter(status == "running"),
        func.count().filter((status == "completed") & in_window),
        func.count().filter((status == "failed") & in_window),
    )
    wanted = status.in_(CALL_ACTIVE_STATUSES) | in_window

    def rows(query) -> list[dict]:
        out = []
        for row in session.execute(query.where(wanted)):
            *keys, queued, running, completed, failed = row
            out.append(
                {
                    "keys": keys,
                    "queued": queued,
                    "running": running,
                    "completed": completed,
                    "failed": failed,
                    "total": queued + running + completed + failed,
                }
            )
        return out

    clients = [
        {"id": r["keys"][0], "name": r["keys"][1], **_counts(r)}
        for r in rows(
            select(ApiKey.id, ApiKey.name, *counts)
            .join(ApiKey, ApiKey.id == FirecrawlCall.api_key_id)
            .group_by(ApiKey.id, ApiKey.name)
        )
    ]
    pool_keys = [
        {"id": r["keys"][0], "name": r["keys"][1], **_counts(r)}
        for r in rows(
            select(FirecrawlKey.id, FirecrawlKey.name, *counts)
            .join(FirecrawlKey, FirecrawlKey.id == FirecrawlCall.firecrawl_key_id)
            .group_by(FirecrawlKey.id, FirecrawlKey.name)
        )
    ]
    stage = func.coalesce(FirecrawlCall.stage, FirecrawlCall.served_by, "none")
    servers = []
    for r in rows(
        select(stage, Worker.id, Worker.name, *counts)
        .outerjoin(Worker, Worker.id == FirecrawlCall.worker_id)
        .group_by(stage, Worker.id, Worker.name)
    ):
        kind, worker_id, worker_name = r["keys"]
        if kind == "worker" and worker_id is None:
            kind = "waiting"
        if kind != "worker":
            # A worker that failed it before does not split these rows
            worker_id = worker_name = None
        servers.append(
            {"kind": kind, "id": worker_id, "name": worker_name, **_counts(r)}
        )
    servers = _merge_servers(servers)
    return {
        "clients": sorted(clients, key=lambda c: c["name"]),
        "servers": servers,
        "firecrawl_keys": sorted(pool_keys, key=lambda k: k["name"]),
    }


def _counts(row: dict) -> dict:
    return {k: row[k] for k in ("queued", "running", "completed", "failed", "total")}


# Server rows after the workers, in this order
_SERVER_ORDER = ("self_hosted", "firecrawl_api", "waiting", "none")


def _merge_servers(rows: list[dict]) -> list[dict]:
    """1 row per worker and per other kind; workers first, by name."""
    merged: dict[tuple, dict] = {}
    for row in rows:
        key = (row["kind"], row["id"])
        if key in merged:
            for field in ("queued", "running", "completed", "failed", "total"):
                merged[key][field] += row[field]
        else:
            merged[key] = dict(row)
    workers = sorted(
        (r for r in merged.values() if r["kind"] == "worker"),
        key=lambda r: r["name"] or "",
    )
    others = sorted(
        (r for r in merged.values() if r["kind"] != "worker"),
        key=lambda r: _SERVER_ORDER.index(r["kind"])
        if r["kind"] in _SERVER_ORDER
        else len(_SERVER_ORDER),
    )
    return workers + others
