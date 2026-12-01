"""Postgres access for incidents and their timeline (psycopg 3, async). Every new event NOTIFYs `incident_events`
with the incident id, so the API can stream the timeline to the UI without polling."""
from __future__ import annotations

import json
import os
import secrets
from typing import Any

import psycopg
from psycopg.rows import dict_row

DSN = os.environ["INCIDENT_DSN"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
  id text PRIMARY KEY, title text NOT NULL, severity text NOT NULL DEFAULT 'SEV2', status text NOT NULL DEFAULT 'open',
  source text NOT NULL, dedup_key text, resource jsonb NOT NULL DEFAULT '{}',
  opened_at timestamptz NOT NULL DEFAULT now(), acknowledged_at timestamptz, mitigated_at timestamptz, resolved_at timestamptz,
  hypothesis text, proposal jsonb, approval_id text, approval_url text, postmortem text,
  model_calls int NOT NULL DEFAULT 0, tool_calls int NOT NULL DEFAULT 0, tokens int NOT NULL DEFAULT 0, cost numeric(12,6) NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS incidents_open ON incidents (dedup_key) WHERE status NOT IN ('resolved', 'needs_human', 'closed');
CREATE TABLE IF NOT EXISTS incident_events (
  id bigserial PRIMARY KEY, incident_id text NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
  ts timestamptz NOT NULL DEFAULT now(), kind text NOT NULL, title text NOT NULL, body jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS incident_events_inc ON incident_events (incident_id, id);
"""


async def conn() -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(DSN, row_factory=dict_row, autocommit=True)


async def init() -> None:
    async with await conn() as c:
        await c.execute(SCHEMA)


async def open_incident(title: str, source: str, dedup_key: str, resource: dict, severity: str = "SEV2") -> tuple[str, bool]:
    """Returns (incident id, created). An alert for something already open becomes an event, not a new incident."""
    async with await conn() as c:
        # still open, or resolved within the cooldown: the alert's own re-notifications (metrics lag the fix by a few
        # minutes) belong to that incident, not to a new one
        row = await (await c.execute(
            "SELECT id FROM incidents WHERE dedup_key=%s AND (status NOT IN ('resolved','needs_human','closed') "
            "OR resolved_at > now() - make_interval(mins => %s)) ORDER BY opened_at DESC LIMIT 1",
            (dedup_key, int(os.environ.get("REOPEN_COOLDOWN_MIN", "30"))))).fetchone()
        if row:
            return row["id"], False
        iid = "INC-" + secrets.token_hex(3).upper()
        await c.execute("INSERT INTO incidents (id, title, source, dedup_key, resource, severity) VALUES (%s,%s,%s,%s,%s::jsonb,%s)",
                        (iid, title, source, dedup_key, json.dumps(resource), severity))
        return iid, True


async def latest_for(dedup_key: str) -> str | None:
    """The most recent incident for an alert key, whatever its status (for the alert's own 'closed' notification)."""
    async with await conn() as c:
        row = await (await c.execute("SELECT id FROM incidents WHERE dedup_key=%s ORDER BY opened_at DESC LIMIT 1", (dedup_key,))).fetchone()
        return row["id"] if row else None


async def update_incident(iid: str, **fields: Any) -> None:
    sets, vals = [], []
    for k, v in fields.items():
        if v is None:
            continue
        if v == "now()":
            sets.append(f"{k} = COALESCE({k}, now())")
        else:
            sets.append(f"{k} = %s")
            vals.append(v)
    if not sets:
        return
    async with await conn() as c:
        await c.execute(f"UPDATE incidents SET {', '.join(sets)} WHERE id=%s", (*vals, iid))
        await c.execute("SELECT pg_notify('incident_events', %s)", (iid,))


async def add_event(iid: str, kind: str, title: str, body: dict) -> None:
    async with await conn() as c:
        await c.execute("INSERT INTO incident_events (incident_id, kind, title, body) VALUES (%s,%s,%s,%s::jsonb)",
                        (iid, kind, title[:500], json.dumps(body, default=str)))
        await c.execute("SELECT pg_notify('incident_events', %s)", (iid,))


async def get_incident(iid: str) -> dict:
    async with await conn() as c:
        return await (await c.execute("SELECT * FROM incidents WHERE id=%s", (iid,))).fetchone() or {}


async def list_incidents(limit: int = 50) -> list[dict]:
    async with await conn() as c:
        return await (await c.execute("SELECT id, title, severity, status, source, opened_at, acknowledged_at, mitigated_at, resolved_at, "
                                      "model_calls, tool_calls, tokens, cost FROM incidents ORDER BY opened_at DESC LIMIT %s", (limit,))).fetchall()


async def list_events(iid: str, after: int = 0) -> list[dict]:
    async with await conn() as c:
        return await (await c.execute("SELECT * FROM incident_events WHERE incident_id=%s AND id>%s ORDER BY id", (iid, after))).fetchall()


async def resumable() -> list[str]:
    """Incidents a restart interrupted (the copilot picks them up again)."""
    async with await conn() as c:
        rows = await (await c.execute("SELECT id FROM incidents WHERE status IN ('open','investigating','proposing','awaiting_approval','mitigating')")).fetchall()
        return [r["id"] for r in rows]
