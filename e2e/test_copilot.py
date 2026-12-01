"""Live conformance of the incident copilot (runs in CI against the real platform)."""
import json
import os

import httpx
import pytest

DOMAIN = os.environ.get("DOMAIN", "jainosoft.com")
BASE = f"https://incident.{DOMAIN}"
MCP = f"https://mcp.{DOMAIN}/mcp"
UA = {"user-agent": "copilot-conformance/1.0"}


def test_health():
    assert httpx.get(BASE + "/health", headers=UA, timeout=30).status_code == 200


def test_webhook_needs_the_token():
    r = httpx.post(BASE + "/hooks/gcm?token=wrong", json={}, headers=UA, timeout=30)
    assert r.status_code == 403


def test_api_needs_a_sign_in():
    assert httpx.get(BASE + "/api/incidents", headers=UA, timeout=30).status_code == 401


def test_login_goes_to_keycloak():
    r = httpx.get(BASE + "/login", headers=UA, timeout=30, follow_redirects=False)
    assert r.status_code in (302, 303, 307) and f"auth.{DOMAIN}" in r.headers["location"]


@pytest.fixture(scope="module")
def ci_token() -> str:
    secret = os.environ.get("CI_CLIENT_SECRET")
    if not secret:
        pytest.skip("CI_CLIENT_SECRET not set")
    r = httpx.post(f"https://auth.{DOMAIN}/realms/mcp/protocol/openid-connect/token", headers=UA, timeout=30,
                   data={"grant_type": "client_credentials", "client_id": "ci", "client_secret": secret})
    r.raise_for_status()
    return r.json()["access_token"]


def _rpc(c: httpx.Client, sid: str | None, payload: dict) -> tuple[dict | None, str | None]:
    h = {"accept": "application/json, text/event-stream", "content-type": "application/json", "mcp-protocol-version": "2025-06-18"}
    if sid:
        h["mcp-session-id"] = sid
    r = c.post(MCP, json=payload, headers=h)
    r.raise_for_status()
    sid = r.headers.get("mcp-session-id", sid)
    if not r.content:
        return None, sid
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        for line in r.text.splitlines():
            if line.startswith("data:"):
                msg = json.loads(line[5:])
                if msg.get("id") == payload.get("id"):
                    return msg, sid
        return None, sid
    return r.json(), sid


def test_incident_tools_behind_the_gateway(ci_token):
    with httpx.Client(timeout=60, headers={**UA, "authorization": f"Bearer {ci_token}"}) as c:
        _, sid = _rpc(c, None, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ci", "version": "1"}}})
        _rpc(c, sid, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        msg, _ = _rpc(c, sid, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = {t["name"] for t in msg["result"]["tools"]}
        assert {"ops-k8s_rollout_history", "ops-k8s_pod_logs", "ops-k8s_recent_events"} <= names
        # destructive tools are hidden from a non-admin, non-remediator identity
        assert "ops-k8s_rollback_deployment" not in names
