"""The incident copilot's brain: investigate → propose → wait for a human → act → verify → postmortem.

It is a client of the platform like any other: a Keycloak service account (`service-account-copilot`, roles mcp-user +
mcp-remediator) for both doors. Read tools through the MCP gateway; model calls through the LLM door (guards, budget,
ledger); a fix only through a destructive MCP tool that project 1's approval gate holds until an admin approves it.
Every step is written to Postgres as a timeline event, which the UI streams.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any

import httpx

from db import add_event, get_incident, update_incident

ISSUER_INTERNAL = os.environ.get("ISSUER_INTERNAL", "http://keycloak.mcp.svc.cluster.local:8080/realms/mcp")
CLIENT_ID = os.environ.get("CLIENT_ID", "copilot")
CLIENT_SECRET = os.environ["CLIENT_SECRET"]
LLM_URL = os.environ.get("LLM_URL", "http://llm-gateway.llm.svc.cluster.local:4000/v1")
MCP_URL = os.environ.get("MCP_URL", "http://agentgateway.mcp.svc.cluster.local:3000/mcp")
MODEL = os.environ.get("COPILOT_MODEL", "gemini-3.8-flash")
WRITE_NAMESPACES = set(os.environ.get("WRITE_NAMESPACES", "demo-apps").split(","))
APPROVAL_WAIT_S = int(os.environ.get("APPROVAL_WAIT_S", "1200"))
VERIFY_WAIT_S = int(os.environ.get("VERIFY_WAIT_S", "300"))
PRICES = {"gemini-3.5-flash-lite": (0.10, 0.40), "gemini-3.5-flash": (0.30, 2.50), "gemini-3.8-flash": (0.50, 3.00)}

READ_TOOLS = ["ops-k8s_list_pods", "ops-k8s_list_deployments", "ops-k8s_recent_events", "ops-k8s_pod_logs",
              "ops-k8s_rollout_history", "ops-cloud_recent_error_logs"]
FIX_TOOLS = {"ops-k8s_restart_deployment", "ops-k8s_rollback_deployment"}

INVESTIGATE = """You are the on-call SRE copilot of a small platform team. An alert fired; investigate it with the read-only tools.
Call exactly ONE tool per step and wait for its result. Be efficient: at most 7 tool calls.
Look at: the pods (phase, restarts), the warning events, the logs of a failing pod, and what changed recently
(rollout_history of the affected deployment: compare the newest revision with the previous one).
When you know enough, answer with ONLY a JSON object, no prose around it:
{"summary": "one sentence for the incident title",
 "impact": "who or what is affected",
 "hypothesis": "the most likely cause, citing the evidence",
 "evidence": ["short facts you observed, with numbers"],
 "confidence": "low|medium|high",
 "proposal": {"tool": "ops-k8s_rollback_deployment or ops-k8s_restart_deployment", "args": {"namespace": "...", "name": "..."},
              "reason": "why this fixes it, and its risk"} or null if no safe automatic fix exists}
Prefer a rollback when the newest revision introduced the failure; a restart only for transient faults."""

POSTMORTEM = """Write a blameless postmortem in Markdown for this incident, from the timeline below. Sections:
## Summary (2 sentences) · ## Impact · ## Timeline (UTC, a table: time | event) · ## Root cause · ## Detection ·
## Resolution · ## What went well · ## Action items (3-5, each with an owner role and a type: prevent/detect/mitigate).
Use only facts from the timeline; mark anything inferred as such. Never name people: write "the on-call admin" for
whoever approved and "the copilot" for this assistant (names would be masked by the platform's guard anyway).
Under 450 words."""


class Platform:
    """Token, LLM door and MCP gateway clients for one incident run."""

    def __init__(self) -> None:
        self._tok, self._exp = "", 0.0
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10))
        self.sid: str | None = None
        self._id = 0
        self.usage = {"model_calls": 0, "tool_calls": 0, "tokens": 0, "cost": 0.0}

    async def token(self) -> str:
        if time.time() > self._exp - 60:
            r = await self.http.post(f"{ISSUER_INTERNAL}/protocol/openid-connect/token",
                                     data={"grant_type": "client_credentials", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
            r.raise_for_status()
            j = r.json()
            self._tok, self._exp = j["access_token"], time.time() + int(j.get("expires_in", 300))
        return self._tok

    # --- MCP (Streamable HTTP JSON-RPC) ---
    async def _rpc(self, method: str, params: dict | None = None, notify: bool = False) -> Any:
        h = {"authorization": f"Bearer {await self.token()}", "accept": "application/json, text/event-stream",
             "content-type": "application/json", "mcp-protocol-version": "2025-06-18"}
        if self.sid:
            h["mcp-session-id"] = self.sid
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self._id += 1
            payload["id"] = self._id
        r = await self.http.post(MCP_URL, json=payload, headers=h)
        if r.status_code >= 400:
            raise RuntimeError(f"MCP {method}: HTTP {r.status_code} {r.text[:200]}")
        self.sid = r.headers.get("mcp-session-id", self.sid)
        if notify or not r.content:
            return None
        msg = None
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    m = json.loads(line[5:])
                    if m.get("id") == payload.get("id"):
                        msg = m
        else:
            msg = r.json()
        if msg is None:
            raise RuntimeError(f"MCP {method}: no response")
        if "error" in msg:
            raise RuntimeError(f"MCP {method}: {json.dumps(msg['error'])[:200]}")
        return msg["result"]

    async def mcp_open(self) -> list[dict]:
        self.sid = None
        await self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "incident-copilot", "version": "1"}})
        await self._rpc("notifications/initialized", notify=True)
        return (await self._rpc("tools/list"))["tools"]

    async def call(self, name: str, args: dict) -> str:
        self.usage["tool_calls"] += 1
        res = await self._rpc("tools/call", {"name": name, "arguments": args})
        return "\n".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))

    # --- LLM door ---
    async def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        body: dict[str, Any] = {"model": MODEL, "messages": messages, "temperature": 0.1}
        if tools:
            body["tools"], body["tool_choice"] = tools, "auto"
        r = await self.http.post(f"{LLM_URL}/chat/completions", json=body, headers={"authorization": f"Bearer {await self.token()}"})
        if r.status_code != 200:
            raise RuntimeError(f"LLM door: HTTP {r.status_code} {r.text[:200]}")
        d = r.json()
        u = d.get("usage") or {}
        self.usage["model_calls"] += 1
        self.usage["tokens"] += int(u.get("total_tokens") or 0)
        pi, po = PRICES.get(d.get("model", MODEL), PRICES["gemini-3.8-flash"])
        self.usage["cost"] += (u.get("prompt_tokens", 0) * pi + u.get("completion_tokens", 0) * po) / 1e6
        return d


def _as_tools(mcp_tools: list[dict], allow: list[str]) -> list[dict]:
    out = []
    for t in mcp_tools:
        if t["name"] in allow:
            schema = dict(t.get("inputSchema") or {"type": "object", "properties": {}})
            schema.pop("$schema", None)
            out.append({"type": "function", "function": {"name": t["name"], "description": (t.get("description") or "")[:300], "parameters": schema}})
    return out


def _json_block(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


async def _save_usage(iid: str, p: Platform) -> None:
    await update_incident(iid, model_calls=p.usage["model_calls"], tool_calls=p.usage["tool_calls"],
                          tokens=p.usage["tokens"], cost=round(p.usage["cost"], 6))


async def investigate(iid: str, p: Platform) -> dict | None:
    inc = await get_incident(iid)
    await update_incident(iid, status="investigating", acknowledged_at="now()")
    await add_event(iid, "status", "Copilot acknowledged; investigating", {"identity": "service-account-copilot", "model": MODEL})
    tools = _as_tools(await p.mcp_open(), READ_TOOLS)
    alert = {k: inc[k] for k in ("title", "source", "resource") if k in inc}
    msgs: list[dict] = [{"role": "system", "content": INVESTIGATE},
                        {"role": "user", "content": "Alert:\n" + json.dumps(alert, default=str)}]
    for _ in range(9):
        d = await p.chat(msgs, tools)
        m = (d.get("choices") or [{}])[0].get("message") or {}
        calls = m.get("tool_calls") or []
        if not calls:
            out = _json_block(m.get("content") or "")
            await _save_usage(iid, p)
            if out is None:
                await add_event(iid, "error", "The model's answer was not JSON", {"text": (m.get("content") or "")[:2000]})
            return out
        msgs.append({"role": "assistant", "content": m.get("content"), "tool_calls": calls})
        for c in calls:
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {}
            t0 = time.perf_counter()
            try:
                res = await p.call(fn.get("name", ""), args)
            except Exception as exc:
                res = f"tool error: {exc}"
            ms = round((time.perf_counter() - t0) * 1000)
            await add_event(iid, "tool", fn.get("name", ""), {"args": args, "result": res[:3000], "ms": ms})
            msgs.append({"role": "tool", "tool_call_id": c.get("id"), "content": res[:6000]})
        await _save_usage(iid, p)
    await add_event(iid, "error", "Investigation stopped after too many tool rounds", {})
    return None


async def propose_and_wait(iid: str, p: Platform, proposal: dict) -> bool:
    tool, args = proposal.get("tool", ""), proposal.get("args") or {}
    if tool not in FIX_TOOLS or args.get("namespace") not in WRITE_NAMESPACES:
        await add_event(iid, "error", "Proposal outside the copilot's remit; left for a human", {"proposal": proposal})
        await update_incident(iid, status="needs_human")
        return False
    first = await p.call(tool, args)
    m = re.search(r"(https?://\S+/approvals/(A-[0-9a-f]+))", first)
    if not m:  # project 1 always gates these tools; anything else is unexpected
        await add_event(iid, "error", f"{tool} answered without an approval step", {"result": first[:2000]})
        await update_incident(iid, status="needs_human")
        return False
    url, aid = m.group(1).rstrip(".,)"), m.group(2)
    await update_incident(iid, status="awaiting_approval", approval_id=aid, approval_url=url)
    await add_event(iid, "approval", "Waiting for an admin to approve the fix in the console", {"tool": tool, "args": args, "url": url, "approval_id": aid})
    t_end = time.time() + APPROVAL_WAIT_S
    while time.time() < t_end:
        await asyncio.sleep(8)
        res = await p.call(tool, args)  # the same call: executes once approved, otherwise says it is still pending
        if res.startswith("DENIED"):
            await add_event(iid, "approval", "The admin denied the fix", {"result": res[:1000]})
            await update_incident(iid, status="needs_human")
            return False
        if res.startswith("APPROVAL REQUIRED"):  # the earlier request expired (project 1's TTL); the gate opened a new one
            m2 = re.search(r"(https?://\S+/approvals/(A-[0-9a-f]+))", res)
            if m2 and m2.group(2) != aid:
                url, aid = m2.group(1).rstrip(".,)"), m2.group(2)
                await update_incident(iid, approval_id=aid, approval_url=url)
                await add_event(iid, "approval", "The request expired unanswered; a new one is waiting", {"tool": tool, "args": args, "url": url, "approval_id": aid})
            continue
        if res.startswith("APPROVAL PENDING"):
            continue
        if not res.startswith("[approved as"):
            await add_event(iid, "error", f"{tool} failed after the approval", {"result": res[:2000]})
            await update_incident(iid, status="needs_human")
            return False
        await update_incident(iid, status="mitigating", mitigated_at="now()")
        await add_event(iid, "action", f"Approved and executed: {tool}", {"args": args, "result": res[:2000]})
        return True
    await add_event(iid, "approval", "No decision within the approval window", {})
    await update_incident(iid, status="needs_human")
    return False


async def verify(iid: str, p: Platform, namespace: str, name: str) -> bool:
    t_end = time.time() + VERIFY_WAIT_S
    last = ""
    while time.time() < t_end:
        await asyncio.sleep(10)
        deps = json.loads(await p.call("ops-k8s_list_deployments", {"namespace": namespace}))
        pods = json.loads(await p.call("ops-k8s_list_pods", {"namespace": namespace}))
        dep = next((d for d in deps if d["name"] == name), None)
        mine = [x for x in pods if x["name"].startswith(name + "-")]
        healthy = dep and dep["ready"] == dep["desired"] and all(x["phase"] == "Running" for x in mine) and len(mine) == dep["desired"]
        last = f"{name}: {dep['ready'] if dep else '?'}/{dep['desired'] if dep else '?'} ready · pods: " + ", ".join(f"{x['name'][-5:]} {x['phase']}" for x in mine)
        if healthy:
            await add_event(iid, "verify", "Recovered: every replica is ready", {"state": last, "image": dep["image"]})
            return True
    await add_event(iid, "verify", "Not recovered within the verification window", {"state": last})
    return False


async def postmortem(iid: str, p: Platform) -> None:
    from db import list_events
    inc = await get_incident(iid)
    evs = await list_events(iid)
    timeline = "\n".join(f"{e['ts'].strftime('%H:%M:%S')} [{e['kind']}] {e['title']} {json.dumps(e['body'], default=str)[:400]}" for e in evs)
    facts = {k: inc.get(k) for k in ("id", "title", "opened_at", "acknowledged_at", "mitigated_at", "resolved_at", "hypothesis")}
    d = await p.chat([{"role": "system", "content": POSTMORTEM}, {"role": "user", "content": json.dumps(facts, default=str) + "\n\nTimeline:\n" + timeline}])
    md = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    await update_incident(iid, postmortem=md)
    await add_event(iid, "postmortem", "Postmortem draft written", {"words": len(md.split())})
    await _save_usage(iid, p)


async def run(iid: str) -> None:
    p = Platform()
    try:
        out = await investigate(iid, p)
        if not out:
            await update_incident(iid, status="needs_human")
            return
        await update_incident(iid, title=out.get("summary") or None, hypothesis=out.get("hypothesis"), proposal=json.dumps(out.get("proposal")),
                              status="proposing")
        await add_event(iid, "hypothesis", out.get("hypothesis") or "", {k: out.get(k) for k in ("impact", "evidence", "confidence")})
        prop = out.get("proposal")
        if not prop:
            await update_incident(iid, status="needs_human")
            await add_event(iid, "status", "No safe automatic fix; a human takes it from here", {})
            return
        await add_event(iid, "proposal", prop.get("reason") or "", {"tool": prop.get("tool"), "args": prop.get("args")})
        if not await propose_and_wait(iid, p, prop):
            return
        a = prop.get("args") or {}
        if await verify(iid, p, a.get("namespace", "demo-apps"), a.get("name", "")):
            await update_incident(iid, status="resolved", resolved_at="now()")
            await postmortem(iid, p)
        else:
            await update_incident(iid, status="needs_human")
    except Exception as exc:
        await add_event(iid, "error", f"{type(exc).__name__}", {"detail": str(exc)[:1500]})
        await update_incident(iid, status="needs_human")
    finally:
        await _save_usage(iid, p)
        await p.http.aclose()
