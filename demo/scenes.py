"""Narrated demo of the incident copilot (python -u demo/scenes.py -> demo/demo.mp4).

Needs: Chrome with --remote-debugging-port=9222 on the DemoProfile, WSL with the drills' venv (~/venvs/p9) and kubectl
for the cluster, Windows python with playwright (drills/ticket.py), DEMO_EXTRA_PATH with ffmpeg, optional DEMO_CI_URL.
Precaptured (replayed in a terminal): the blast-radius drill, a pending ticket for the ops-chat scene, the identity
drill, the ops digest through MCP. Live: the n8n editor, the customer form, the execution view, the approval, ops-chat.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from recorder import Demo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROJECT = "bj-ai-platform"
DOMAIN = "jainosoft.com"
INC = f"https://incident.{DOMAIN}"
CONSOLE = f"https://console.{DOMAIN}"
CDP_URL = os.environ.get("DEMO_CDP_URL", "http://127.0.0.1:9222")
CI_URL = os.environ.get("DEMO_CI_URL", "")
PY = "~/venvs/p9/bin/python"

for p in os.environ.get("DEMO_EXTRA_PATH", "").split(os.pathsep):
    if p:
        os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]
os.chdir(ROOT)


def wsl(cmd: str, timeout: int = 900) -> str:
    root = "/mnt/" + ROOT.drive[0].lower() + ROOT.as_posix()[2:]
    full = f"source ~/.gcp-env.sh 2>/dev/null; cd {root}; export PY={PY} DOMAIN={DOMAIN}; {cmd}"
    try:
        r = subprocess.run(["wsl", "-e", "bash", "-c", full], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


GIT_BASH = "C:/Program Files/Git/bin/bash.exe"
DRILL_ENV: dict[str, str] = {}


def gbash(cmd: str, timeout: int = 900) -> str:
    """Run a drill in Git Bash with Windows kubectl and python: WSL's NAT dropped SYNs to Cloudflare (20-30 s connects)."""
    env = {**os.environ, **DRILL_ENV, "PY": "python", "DOMAIN": DOMAIN, "CTX": "gke_bj-ai-platform_us-central1_ai-platform", "PYTHONIOENCODING": "utf-8"}
    try:
        r = subprocess.run([GIT_BASH, "-c", cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=ROOT, env=env)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


def win(args: list[str], timeout: int = 400) -> str:
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=ROOT)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


def secrets() -> dict:
    out = subprocess.run(f"gcloud secrets versions access latest --secret platform-secrets --project {PROJECT}", shell=True,
                         capture_output=True, text=True).stdout
    return json.loads(out[out.index("{"):])


def cdp_available() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(CDP_URL + "/json/version", timeout=2):
            return True
    except Exception:
        return False


async def type_cmd(page, cmd: str, type_delay: int = 7, chunk: int = 4) -> None:
    await page.evaluate("(c) => window.__prompt(c)", "")
    for i in range(0, len(cmd), chunk):
        await page.evaluate("(c) => window.__type(c)", cmd[i:i + chunk])
        await asyncio.sleep(type_delay * chunk / 1000)


async def replay(page, steps, spread: float, type_delay: int = 5, hold: float = 2.0) -> None:
    n = max(len(steps), 1)
    pause = max(0.4, min(3.0, spread / n / 2))
    for cmd, out in steps:
        await type_cmd(page, cmd, type_delay)
        await asyncio.sleep(pause)
        await page.evaluate("(o) => window.__output(o)", out)
        await asyncio.sleep(pause)
    await asyncio.sleep(hold)


NUDGE = ("() => { let d = document.getElementById('demo-nudge'); if (!d) { d = document.createElement('div'); d.id = 'demo-nudge';"
         " d.style.cssText = 'position:fixed;left:0;top:0;width:2px;height:2px;z-index:9999;background:#070b16;'; document.body.appendChild(d); }"
         " d.style.background = d.style.background === 'rgb(7, 11, 22)' ? 'rgb(7, 11, 23)' : 'rgb(7, 11, 22)'; return d.style.background; }")


def clean(s: str) -> str:
    return "\n".join(l for l in s.splitlines() if l.strip() and "WARNING" not in l and not l.startswith("{\"level\""))


NARRATION = {
    "arch": (
        "Project four of the series: an incident copilot. A Cloud Monitoring alert on container restarts calls a webhook and opens an incident. The copilot has its own "
        "Keycloak identity with two roles: read the platform through the MCP gateway, and request, only request, a restart or a rollback. It thinks through the LLM "
        "door with Gemini, investigates like an on-call engineer, writes a hypothesis with evidence, and proposes a fix. Project one's approval gate holds the fix "
        "until an admin approves it; then the copilot executes it, verifies recovery, and drafts the postmortem. Every step is a timeline event in Postgres, "
        "streamed live to the incident page."
    ),
    "break": (
        "The drill: a release of shop-web whose new start command needs a payment URL nobody configured. The pipeline writes its change-cause, the pods start, "
        "exit with a fatal config error, and crash-loop. Both replicas are down."
    ),
    "alert": (
        "Nobody pages anyone. Cloud Monitoring sees the restarts climbing, the policy fires, its webhook reaches the copilot through the tunnel, and an incident "
        "opens on its own."
    ),
    "investigate": (
        "The copilot acknowledges within a second and starts reading, one tool per step, under its own identity: the pods and their restarts, the failing pod's "
        "log with the fatal message, the rollout history with what changed between the newest revision and the one before, and the warning events. Twenty seconds later it has "
        "a hypothesis with evidence and confidence, and a proposal: roll shop-web back."
    ),
    "approve": (
        "That proposal is only a request. The gateway lets this role ask for a rollback, and project one's gate answers: approval required. The incident page "
        "links to the request. The on-call admin reads the evidence in the console, adds a reason, and approves."
    ),
    "recover": (
        "The copilot was re-sending the same call; this time it runs. The previous revision's pod template replaces the bad one, the copilot watches until every "
        "replica is ready, and resolves the incident. Then it drafts the postmortem from the timeline: summary, impact, a timeline table, root cause, detection, "
        "resolution and action items, for a person to edit."
    ),
    "wrap": (
        "In the repository: the copilot and its API, the React timeline, the Terraform alert, the two new tools in project one with the remediator rule, the drill, "
        "and the lessons. The pattern is least privilege for an agent: it can read, reason and ask, and a person decides. Next in the series: durable workflows "
        "with Temporal. Thanks for watching."
    ),
}


async def keycloak_signin(tab, start_url: str, ready_sel: str, password: str) -> None:
    await tab.goto(start_url, wait_until="load", timeout=90000)
    try:
        await tab.locator("#username").or_(tab.locator(ready_sel)).first.wait_for(timeout=90000)
        if await tab.locator("#username").count():
            await tab.fill("#username", "alice")
            await tab.fill("#password", password)
            await tab.click("#kc-login")
        await tab.wait_for_selector(ready_sel, timeout=60000)
    except Exception as exc:
        print("  ! sign-in", start_url, type(exc).__name__)


async def api_get(tab, path: str):
    return await tab.evaluate("async (p) => { const r = await fetch(p, {cache: 'no-store'}); return r.ok ? await r.json() : null; }", path)


async def main() -> None:
    if not cdp_available():
        sys.exit("needs Chrome with --remote-debugging-port=9222 (DemoProfile)")
    demo = Demo(out_dir=HERE, cdp_url=CDP_URL, max_silence=5.0, tail=4.0)
    await demo.prepare(*NARRATION.values())
    alen = {k: (await demo._tts(v))[1] for k, v in NARRATION.items()}
    sec = secrets()
    DRILL_ENV.update({"ALICE_PASSWORD": sec["ALICE_PASSWORD"], "BOB_PASSWORD": sec["BOB_PASSWORD"], "INC_PW": sec["INCIDENT_DB_PASSWORD"]})
    measured: dict[str, str] = {}

    # ---- precapture: a clean slate, then the bad release (the alert needs ~4 minutes; the first scenes cover part of it) ----
    print(gbash("kubectl --context $CTX -n mcp exec postgres-0 -- env PGPASSWORD=\"$INC_PW\" psql -U incident -d incident -qc 'DELETE FROM incidents' && echo cleared"))
    status_before = clean(gbash("bash drills/bad-deploy.sh status"))
    t_break = time.time()
    broke = clean(gbash("bash drills/bad-deploy.sh break 2>&1 | grep -v Warning"))
    await asyncio.sleep(40)
    status_after = clean(gbash("bash drills/bad-deploy.sh status"))
    print("  before:", status_before.replace("\n", " / "), "| after:", status_after.replace("\n", " / "))

    page = await demo.start()
    console = await demo.new_tab(f"{CONSOLE}/")
    await keycloak_signin(console, f"{CONSOLE}/login", "text=sign out", sec["ALICE_PASSWORD"])
    inc = await demo.new_tab(f"{INC}/")
    await keycloak_signin(inc, f"{INC}/login", "text=Incidents", sec["ALICE_PASSWORD"])
    ci_tab = await demo.new_tab(CI_URL) if CI_URL else None
    if ci_tab is not None:
        await ci_tab.emulate_media(color_scheme="dark")
        await ci_tab.reload(wait_until="load")
    await demo.capture(page)

    async def show_arch() -> None:
        await demo.capture(page)
        await page.goto((ROOT / "docs" / "architecture.html").as_uri(), wait_until="commit")
        await page.wait_for_selector(".wrap", timeout=15000)
        if measured:
            order = ["detect", "diagnose", "fix", "cost", "safety"]
            await page.evaluate("(m) => m.forEach((t,i) => { const el = document.getElementById('m'+(i+1)); if (el && t) el.textContent = t; })", [measured.get(k, "") for k in order])
        await page.evaluate("() => { document.body.style.zoom = '1.27'; }")
        for _ in range(4):
            await page.evaluate(NUDGE)
            await asyncio.sleep(0.6)

    # ---- 1 architecture ----
    await show_arch()

    async def s1():
        for _ in range(int(alen["arch"] / 2) + 1):
            await asyncio.sleep(2.0)
            await page.evaluate(NUDGE)
    await demo.scene("Architecture", NARRATION["arch"], s1)

    # ---- 2 the bad release (replayed) ----
    await demo.capture(page)
    await demo.terminal("Drill: a bad release of shop-web", [])
    await asyncio.sleep(0.5)

    async def s2():
        await replay(page, [("drills/bad-deploy.sh status   # before", status_before), ("drills/bad-deploy.sh break", broke),
                            ("drills/bad-deploy.sh status   # 40 s later", status_after)], spread=alen["break"] * 0.6, hold=2.0)
    await demo.scene("The bad release", NARRATION["break"], s2, hold=0.6)

    # ---- 3 the alert opens an incident (waits for Cloud Monitoring; the wait is cut as dead air) ----
    iid = None
    for _ in range(150):
        rows = await api_get(inc, "/api/incidents") or []
        if rows:
            iid = rows[0]["id"]
            break
        await asyncio.sleep(3)
    print(f"  alert → incident {iid} after {time.time() - t_break:.0f}s")

    async def s3():
        await demo.capture(inc)
        await inc.goto(f"{INC}/", wait_until="load")
        await asyncio.sleep(alen["alert"] * 0.6)
        await inc.locator("tbody tr").first.click()
        await asyncio.sleep(2.0)
    await demo.scene("The alert", NARRATION["alert"], s3, hold=0.4)

    # ---- 4 investigation, live ----
    async def s4():
        await demo.capture(inc)
        for _ in range(60):
            d = await api_get(inc, f"/api/incidents/{iid}")
            if d and d["incident"]["status"] in ("awaiting_approval", "needs_human", "resolved"):
                break
            await asyncio.sleep(2)
        await asyncio.sleep(2.0)
        await inc.mouse.wheel(0, 500)
        await asyncio.sleep(alen["investigate"] * 0.25)
        await inc.mouse.wheel(0, -500)
        await asyncio.sleep(1.5)
    await demo.scene("The investigation", NARRATION["investigate"], s4, hold=0.6)

    # ---- 5 a human approves in the console ----
    detail = (await api_get(inc, f"/api/incidents/{iid}") or {}).get("incident", {})
    url = detail.get("approval_url")

    async def s5():
        await demo.capture(inc)
        await asyncio.sleep(alen["approve"] * 0.3)
        if url:
            await console.goto(url, wait_until="load")
            await demo.capture(console)
            await asyncio.sleep(alen["approve"] * 0.25)
            await console.locator("input[name=reason]").click()
            await console.keyboard.type("rev 8 needs PAYMENT_API_URL; roll back, fix the config in CI", delay=24)
            await asyncio.sleep(0.6)
            await console.get_by_role("button", name="Approve").click()
            await asyncio.sleep(2.5)
        else:
            print("  ! no approval url; status", detail.get("status"))
    await demo.scene("A human decides", NARRATION["approve"], s5, hold=0.6)
    t_approved = time.time()

    # ---- 6 recovery + postmortem ----
    async def s6():
        await demo.capture(inc)
        for _ in range(90):
            d = (await api_get(inc, f"/api/incidents/{iid}") or {}).get("incident", {})
            if d.get("status") in ("resolved", "needs_human") and (d.get("postmortem") or d.get("status") == "needs_human"):
                break
            await asyncio.sleep(2)
        await asyncio.sleep(2.0)
        for _ in range(6):
            await inc.mouse.wheel(0, 650)
            await asyncio.sleep(alen["recover"] * 0.09)
        await asyncio.sleep(1.5)
    await demo.scene("Recovery and postmortem", NARRATION["recover"], s6, hold=0.8)

    # ---- numbers from the incident itself ----
    d = await api_get(inc, f"/api/incidents/{iid}") or {"incident": {}, "events": []}
    i, evs = d["incident"], d["events"]
    from datetime import datetime
    ts = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None
    hyp = next((e for e in evs if e["kind"] == "hypothesis"), None)
    ver = next((e for e in evs if e["kind"] == "verify"), None)
    tools = sum(1 for e in evs if e["kind"] == "tool")
    if i.get("opened_at"):
        measured["detect"] = f"detect: alert {(ts(i['opened_at']) - t_break) / 60:.1f} min after the bad release · acknowledged in {ts(i['acknowledged_at']) - ts(i['opened_at']):.0f} s"
    if hyp:
        measured["diagnose"] = f"diagnose: {tools} tool calls · hypothesis and rollback proposal in {ts(hyp['ts']) - ts(i['opened_at']):.0f} s"
    if ver:
        measured["fix"] = f"fix: approved → rolled back → every replica ready in {ts(ver['ts']) - t_approved:.0f} s"
    measured["cost"] = f"cost: {i.get('model_calls')} model calls · {int(i.get('tokens') or 0):,} tokens · ${float(i.get('cost') or 0):.3f}"
    measured["safety"] = "safety: the copilot could only ask; the fix waited for a person"
    measured["status"] = i.get("status", "?")

    # ---- 7 wrap ----
    await show_arch()

    async def s7():
        if ci_tab is not None:
            await demo.capture(ci_tab)
            await asyncio.sleep(alen["wrap"] * 0.35)
            await demo.capture(page)
        for _ in range(int(alen["wrap"] * 0.6 / 2) + 1):
            await asyncio.sleep(2.0)
            await page.evaluate(NUDGE)
    await demo.scene("Wrap-up", NARRATION["wrap"], s7, hold=1.5)

    (HERE / "measured.json").write_text(json.dumps(measured, indent=1, ensure_ascii=False), encoding="utf-8")
    print("measured:", json.dumps(measured, indent=1, ensure_ascii=False))
    await demo.finish("demo")


if __name__ == "__main__":
    asyncio.run(main())
