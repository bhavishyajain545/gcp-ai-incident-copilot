#!/usr/bin/env bash
# Confidential Keycloak client `copilot` (idempotent): authorization-code flow for the UI sign-in, and a service
# account for the copilot itself with realm roles mcp-user (read tools) + mcp-remediator (may REQUEST a restart or a
# rollback; project 1's approval gate still needs an admin for each one).
# usage: COPILOT_CLIENT_SECRET=... KC_ADMIN_PASSWORD=... DOMAIN=... [KCTX=...] ./keycloak/copilot-client.sh
set -euo pipefail
: "${COPILOT_CLIENT_SECRET:?}" "${KC_ADMIN_PASSWORD:?}" "${DOMAIN:?}"
KCTX="${KCTX:-$(kubectl config current-context)}"
POD="$(kubectl --context "$KCTX" -n mcp get pod -l app=keycloak -o jsonpath='{.items[0].metadata.name}')"
kc() { kubectl --context "$KCTX" -n mcp exec "$POD" -- /opt/keycloak/bin/kcadm.sh "$@"; }
kc config credentials --server http://localhost:8080 --realm master --user admin --password "$KC_ADMIN_PASSWORD" >/dev/null
kc get roles/mcp-remediator -r mcp >/dev/null 2>&1 || kc create roles -r mcp -s name=mcp-remediator \
  -s 'description=Service role of the incident copilot: may request restart_deployment and rollback_deployment' >/dev/null
ID="$(kc get clients -r mcp -q clientId=copilot --fields id --format csv --noquotes | tr -d '\r' | head -1)"
if [ -z "$ID" ]; then
  kc create clients -r mcp -s clientId=copilot -s enabled=true -s publicClient=false -s "secret=$COPILOT_CLIENT_SECRET" \
    -s serviceAccountsEnabled=true -s standardFlowEnabled=true -s directAccessGrantsEnabled=false -s fullScopeAllowed=true \
    -s "redirectUris=[\"https://incident.${DOMAIN}/auth/callback\"]" -s "webOrigins=[\"https://incident.${DOMAIN}\"]" \
    -s 'description=Incident copilot: UI sign-in + the copilot service account' >/dev/null
  echo "client copilot created"
else
  kc update "clients/$ID" -r mcp -s "secret=$COPILOT_CLIENT_SECRET" >/dev/null
  echo "client copilot exists (secret refreshed)"
fi
for r in default-roles-mcp mcp-user mcp-remediator; do kc add-roles -r mcp --uusername service-account-copilot --rolename "$r" >/dev/null 2>&1 || true; done
echo "service-account-copilot roles: $(kc get-roles -r mcp --uusername service-account-copilot --effective --fields name --format csv --noquotes | tr -d '\r' | grep mcp- | tr '\n' ' ')"
