#!/usr/bin/env bash
# Incident copilot on the shared ai-platform cluster (projects 1 and 2 must be running).
#   ./deploy.sh              # secrets -> keycloak -> db -> image -> app -> terraform (alert + webhook) -> tunnel (project 1)
#   ./deploy.sh secrets | db | images [TAG] | app | alert | tunnel
set -euo pipefail
cd "$(dirname "$0")"
MODE="${1:-full}"
tfv() { grep -E "^$1" terraform/terraform.tfvars | cut -d'"' -f2; }
export PROJECT_ID="$(tfv project_id)" REGION="$(tfv region)" DOMAIN="$(tfv domain)"
export REGISTRY="${REGION}-docker.pkg.dev/${PROJECT_ID}/apps"
export IMAGE_TAG="$(cat .image_tag 2>/dev/null || echo v1)"
CTX="gke_${PROJECT_ID}_${REGION}_ai-platform"
P1="${P1_DIR:-../09-mcp-gateway}"
say() { printf '\n== %s\n' "$*"; }
k() { kubectl --context "$CTX" "$@"; }
secret() { printf '%s' "$SECRETS" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }

load_secrets() {
  local json new
  json="$(gcloud secrets versions access latest --secret platform-secrets --project "$PROJECT_ID")"
  new="$(printf '%s' "$json" | python3 -c '
import json, sys, secrets
d = json.load(sys.stdin)
for k in ("COPILOT_CLIENT_SECRET", "INCIDENT_HOOK_TOKEN", "INCIDENT_DB_PASSWORD", "COPILOT_SESSION_SECRET"):
    d.setdefault(k, secrets.token_urlsafe(32))
print(json.dumps(d))')"
  [ "$new" != "$json" ] && printf '%s' "$new" | gcloud secrets versions add platform-secrets --project "$PROJECT_ID" --data-file=- >/dev/null && echo "platform-secrets: added copilot keys"
  SECRETS="$new"
}

secrets() {
  say "secrets + Keycloak client copilot"
  load_secrets
  k apply -f <(envsubst '${REGISTRY} ${IMAGE_TAG} ${DOMAIN}' < k8s/copilot.yaml | python3 -c "import sys; print(sys.stdin.read().split('---')[0])") >/dev/null
  k -n incident create secret generic copilot-secrets --dry-run=client -o yaml \
    --from-literal=CLIENT_SECRET="$(secret COPILOT_CLIENT_SECRET)" --from-literal=HOOK_TOKEN="$(secret INCIDENT_HOOK_TOKEN)" \
    --from-literal=SESSION_SECRET="$(secret COPILOT_SESSION_SECRET)" \
    --from-literal=INCIDENT_DSN="postgresql://incident:$(secret INCIDENT_DB_PASSWORD)@postgres.mcp.svc.cluster.local:5432/incident" | k apply -f - >/dev/null
  COPILOT_CLIENT_SECRET="$(secret COPILOT_CLIENT_SECRET)" KC_ADMIN_PASSWORD="$(secret KC_ADMIN_PASSWORD)" KCTX="$CTX" bash keycloak/copilot-client.sh
}

db() {
  say "db incident"
  [ -n "${SECRETS:-}" ] || load_secrets
  k -n mcp exec -i postgres-0 -- env PGPASSWORD="$(secret POSTGRES_PASSWORD)" psql -U postgres -v ON_ERROR_STOP=1 -q -v pw="$(secret INCIDENT_DB_PASSWORD)" -f - < sql/incident.sql
  echo "db ready"
}

images() {
  local TAG="${1:-v$(date -u +%m%d%H%M)}"
  say "image $TAG"
  gcloud builds submit --project "$PROJECT_ID" --region "$REGION" --config cloudbuild.yaml --substitutions="_TAG=${TAG},_REGION=${REGION}" . --quiet | tail -1
  echo "$TAG" > .image_tag; export IMAGE_TAG="$TAG"
}

app() {
  say "app (image $IMAGE_TAG)"
  envsubst '${REGISTRY} ${IMAGE_TAG} ${DOMAIN}' < k8s/copilot.yaml | k apply -f - >/dev/null
  k -n incident rollout restart deploy/copilot >/dev/null 2>&1 || true
  k -n incident rollout status deploy/copilot --timeout=5m
}

alert() {
  say "terraform: alert policy + webhook channel + log sink"
  terraform -chdir=terraform init -input=false >/dev/null
  terraform -chdir=terraform apply -input=false -auto-approve | tail -2
}

tunnel() { (cd "$P1" && ./deploy.sh tunnel); }

case "$MODE" in
  secrets) secrets ;;
  db) db ;;
  images) images "${2:-}" ;;
  app) app ;;
  alert) alert ;;
  tunnel) tunnel ;;
  full) secrets; db; images v1; app; tunnel; alert ;;
  *) echo "unknown mode $MODE"; exit 2 ;;
esac
