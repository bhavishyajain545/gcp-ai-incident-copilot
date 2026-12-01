#!/usr/bin/env bash
# Chaos drill: ship a "release" of shop-web whose new start command needs a config value that is not there, so every
# new pod crash-loops (the old ReplicaSet keeps serving until maxUnavailable is spent). The change-cause annotation is
# what a real CI pipeline would write; the copilot finds it in rollout_history.
#   ./drills/bad-deploy.sh          break it
#   ./drills/bad-deploy.sh status   pods + revisions
set -euo pipefail
CTX="${CTX:-gke_bj-ai-platform_us-central1_ai-platform}"
k() { kubectl --context "$CTX" -n demo-apps "$@"; }
case "${1:-break}" in
  break)
    k patch deployment shop-web -p '{
      "metadata": {"annotations": {"kubernetes.io/change-cause": "release 2026.12.1: payments via new PAYMENT_API_URL (CI build 4812)"}},
      "spec": {"strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 1, "maxSurge": 1}},
               "template": {"spec": {"containers": [{"name": "web",
                 "command": ["sh", "-c", "if [ -z \"$PAYMENT_API_URL\" ]; then echo \"FATAL config: PAYMENT_API_URL is not set; refusing to start\" >&2; exit 1; fi; exec nginx -g \"daemon off;\""]}]}}}}' >/dev/null
    echo "shop-web: release 2026.12.1 rolled out (it needs PAYMENT_API_URL, which nobody set)" ;;
  status)
    k get pods -l app=shop-web -o wide --no-headers | awk '{print $1, $2, $3, $4}'
    k get rs -l app=shop-web --no-headers | awk '$2>0 || $3>0 {print "rs", $1, "desired="$2, "ready="$4}' ;;
esac
