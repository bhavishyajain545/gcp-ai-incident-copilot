"""incident-copilot API: alert intake, incident timeline (live), Keycloak sign-in for the UI.

POST /hooks/gcm?token=…     Cloud Monitoring webhook (token auth) → open an incident (deduplicated) → copilot run
POST /api/incidents         an admin pages the copilot by hand (drills, or an alert source without a webhook)
GET  /api/incidents[/{id}]  list / detail with the timeline
GET  /api/incidents/{id}/stream   server-sent events from Postgres LISTEN/NOTIFY
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import os
import time
from typing import Any

import psycopg
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import agent
import db

ISSUER = os.environ["ISSUER"]
CLIENT_ID = os.environ.get("CLIENT_ID", "copilot")
CLIENT_SECRET = os.environ["CLIENT_SECRET"]
PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://localhost:8080")
HOOK_TOKEN = os.environ["HOOK_TOKEN"]
CONSOLE_URL = os.environ.get("CONSOLE_URL", "")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

app = FastAPI(title="incident-copilot")
app.add_middleware(SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], https_only=PUBLIC_URL.startswith("https"), same_site="lax")
if os.path.isdir(os.path.join(STATIC, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(STATIC, "assets")), name="assets")
oauth = OAuth()
oauth.register("keycloak", client_id=CLIENT_ID, client_secret=CLIENT_SECRET, server_metadata_url=f"{ISSUER}/.well-known/openid-configuration",
               client_kwargs={"scope": "openid profile email"})
RUNNING: dict[str, asyncio.Task] = {}


def start(iid: str) -> None:
    if iid in RUNNING and not RUNNING[iid].done():
        return
    RUNNING[iid] = asyncio.create_task(agent.run(iid))


@app.on_event("startup")
async def startup() -> None:
    await db.init()
    for iid in await db.resumable():  # a restart resumes interrupted incidents
        await db.add_event(iid, "status", "Copilot restarted; resuming", {})
        start(iid)


# ---------------------------------------------------------------- auth
def user_of(request: Request) -> dict | None:
    return request.session.get("user")


def require(request: Request, admin: bool = False) -> dict:
    u = user_of(request)
    if not u:
        raise HTTPException(401, "sign in")
    if admin and "mcp-admin" not in u.get("roles", []):
        raise HTTPException(403, "mcp-admin only")
    return u


@app.get("/login")
async def login(request: Request):
    return await oauth.keycloak.authorize_redirect(request, f"{PUBLIC_URL}/auth/callback")


@app.get("/auth/callback")
async def callback(request: Request):
    tok = await oauth.keycloak.authorize_access_token(request)
    p = tok["access_token"].split(".")[1]
    p += "=" * (-len(p) % 4)
    claims = json.loads(base64.urlsafe_b64decode(p))
    info = tok.get("userinfo") or {}
    request.session["user"] = {"name": info.get("preferred_username", "?"), "email": info.get("email", ""),
                               "roles": sorted(r for r in claims.get("realm_access", {}).get("roles", []) if r.startswith("mcp-"))}
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@app.get("/health")
def health():
    return {"ok": True, "running": sum(1 for t in RUNNING.values() if not t.done())}


@app.get("/api/session")
def session(request: Request):
    return {"user": user_of(request), "console": CONSOLE_URL}


# ---------------------------------------------------------------- intake
@app.post("/hooks/gcm")
async def gcm(request: Request, token: str = ""):
    if not hmac.compare_digest(token, HOOK_TOKEN):
        raise HTTPException(403, "bad token")
    body = await request.json()
    inc = body.get("incident") or {}
    labels = ((inc.get("resource") or {}).get("labels") or {}) | (inc.get("metric", {}).get("labels") or {})
    key = f"gcm:{inc.get('policy_name')}:{labels.get('namespace_name', '')}"
    if (inc.get("state") or "").lower() == "closed":  # never opens anything: it annotates the incident it belongs to
        iid = await db.latest_for(key)
        if iid:
            await db.add_event(iid, "alert", "Cloud Monitoring closed the alert", {"summary": inc.get("summary")})
        return {"ok": True, "incident": iid}
    title = inc.get("summary") or inc.get("policy_name") or "alert"
    iid, created = await db.open_incident(title[:200], "cloud-monitoring", key, {"labels": labels, "policy": inc.get("policy_name"),
                                                                                "condition": inc.get("condition_name"), "url": inc.get("url")})
    await db.add_event(iid, "alert", "Alert fired: " + (inc.get("policy_name") or "cloud monitoring"),
                       {"summary": inc.get("summary"), "labels": labels, "observed": inc.get("observed_value"), "url": inc.get("url")})
    if created:
        start(iid)
    return {"incident": iid, "created": created}


@app.post("/api/incidents")
async def page_copilot(request: Request):
    u = require(request, admin=True)
    body = await request.json()
    ns = body.get("namespace", "demo-apps")
    title = body.get("title") or f"Manual page: something is wrong in {ns}"
    iid, created = await db.open_incident(title[:200], f"manual ({u['name']})", f"manual:{ns}", {"labels": {"namespace_name": ns}})
    await db.add_event(iid, "alert", f"Paged by {u['name']}", {"note": body.get("note", ""), "namespace": ns})
    if created:
        start(iid)
    return {"incident": iid, "created": created}


# ---------------------------------------------------------------- read
def _js(x: Any) -> Any:
    return json.loads(json.dumps(x, default=str))


@app.get("/api/incidents")
async def incidents(request: Request):
    require(request)
    return _js(await db.list_incidents())


@app.get("/api/incidents/{iid}")
async def incident(request: Request, iid: str):
    require(request)
    inc = await db.get_incident(iid)
    if not inc:
        raise HTTPException(404)
    return _js({"incident": inc, "events": await db.list_events(iid)})


@app.get("/api/incidents/{iid}/stream")
async def stream(request: Request, iid: str, after: int = 0):
    require(request)

    async def gen():
        last = after
        async with await psycopg.AsyncConnection.connect(db.DSN, autocommit=True) as c:
            await c.execute("LISTEN incident_events")
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                evs = await db.list_events(iid, last)
                if evs:
                    last = evs[-1]["id"]
                    yield "data: " + json.dumps({"events": _js(evs), "incident": _js(await db.get_incident(iid))}) + "\n\n"
                try:
                    async for n in c.notifies(timeout=15):
                        if n.payload == iid:
                            break
                    else:
                        yield ": keep-alive\n\n"
                except TypeError:  # older psycopg without timeout=: fall back to a short poll
                    await asyncio.sleep(2)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})


@app.get("/{path:path}")
def spa(path: str):
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"cache-control": "no-cache"})
