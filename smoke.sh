#!/usr/bin/env bash
# Smoke test: copilot up, webhook rejects a bad token, UI redirects to Keycloak, the copilot identity has its roles and
# can read through the MCP gateway (rollout_history), the alert policy exists and is enabled.
set -uo pipefail
cd "$(dirname "$0")"
DOMAIN="$(grep -E '^domain' terraform/terraform.tfvars | cut -d'"' -f2)"
PROJECT_ID="$(grep -E '^project_id' terraform/terraform.tfvars | cut -d'"' -f2)"
CTX="gke_${PROJECT_ID}_us-central1_ai-platform"
k() { kubectl --context "$CTX" "$@"; }
ok=0; bad=0
check() { if eval "$2" >/dev/null 2>&1; then echo "  ok   $1"; ok=$((ok+1)); else echo "  FAIL $1"; bad=$((bad+1)); fi; }
code() { curl -s -o /dev/null -w '%{http_code}' -A smoke/1.0 --max-time 30 "$@"; }
echo "== incident copilot smoke ($DOMAIN)"
check "copilot pod ready" "[ \"\$(k -n incident get deploy copilot -o jsonpath='{.status.readyReplicas}')\" = 1 ]"
check "health 200" "[ \"\$(code https://incident.$DOMAIN/health)\" = 200 ]"
check "webhook rejects a bad token (403)" "[ \"\$(code -X POST -H content-type:application/json -d {} https://incident.$DOMAIN/hooks/gcm?token=nope)\" = 403 ]"
check "API needs a sign-in (401)" "[ \"\$(code https://incident.$DOMAIN/api/incidents)\" = 401 ]"
check "login redirects to Keycloak" "curl -s -o /dev/null -w '%{redirect_url}' https://incident.$DOMAIN/login | grep -q auth.$DOMAIN"
check "copilot identity reads rollout_history through the gateway" "k -n incident exec deploy/copilot -- python -c \"
import asyncio, agent
async def m():
    p = agent.Platform(); await p.mcp_open(); r = await p.call('ops-k8s_rollout_history', {'namespace': 'demo-apps', 'name': 'shop-web', 'limit': 1}); assert 'revision' in r
asyncio.run(m())\""
check "alert policy enabled" "gcloud alpha monitoring policies list --project $PROJECT_ID --filter='displayName=\"demo-apps: containers restarting\"' --format='value(enabled)' | grep -qi true"
echo "== $ok ok, $bad failed"
[ "$bad" -eq 0 ]
