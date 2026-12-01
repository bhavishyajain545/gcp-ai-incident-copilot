#!/usr/bin/env bash
# Remove the incident copilot only: alert policy + channel + sink (terraform), namespace incident, database incident,
# Keycloak client copilot. Project 1's tools and the mcp-remediator rule stay (harmless without the client).
set -euo pipefail
cd "$(dirname "$0")"
tfv() { grep -E "^$1" terraform/terraform.tfvars | cut -d'"' -f2; }
PROJECT_ID="$(tfv project_id)"; REGION="$(tfv region)"; CTX="gke_${PROJECT_ID}_${REGION}_ai-platform"
k() { kubectl --context "$CTX" "$@"; }
J="$(gcloud secrets versions access latest --secret platform-secrets --project "$PROJECT_ID")"
sec() { printf '%s' "$J" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
echo "== terraform"; terraform -chdir=terraform destroy -input=false -auto-approve | tail -1
echo "== namespace incident"; k delete namespace incident --ignore-not-found --wait=true
echo "== database"; printf 'DROP DATABASE IF EXISTS incident WITH (FORCE);\nDROP ROLE IF EXISTS incident;\n' | k -n mcp exec -i postgres-0 -- env PGPASSWORD="$(sec POSTGRES_PASSWORD)" psql -U postgres -q
echo "== keycloak client copilot"
POD="$(k -n mcp get pod -l app=keycloak -o jsonpath='{.items[0].metadata.name}')"
k -n mcp exec "$POD" -- /opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080 --realm master --user admin --password "$(sec KC_ADMIN_PASSWORD)" >/dev/null
ID="$(k -n mcp exec "$POD" -- /opt/keycloak/bin/kcadm.sh get clients -r mcp -q clientId=copilot --fields id --format csv --noquotes | tr -d '\r' | head -1)"
[ -n "$ID" ] && k -n mcp exec "$POD" -- /opt/keycloak/bin/kcadm.sh delete "clients/$ID" -r mcp || true
echo "done (the tunnel route incident.<domain> stays in project 1's config)"
