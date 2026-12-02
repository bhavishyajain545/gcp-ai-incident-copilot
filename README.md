# Incident copilot: from a Cloud Monitoring alert to a verified fix and a postmortem, with a human on the fix

> **Live environment: offline.** The cluster behind this project has been cleaned up; the narrated demo and the docs show it running, and [REBUILD.md](REBUILD.md) recreates it on your own domain.

[![architecture](docs/architecture.png)](demo/demo.mp4)

Fourth project of the AI-platform series, on the same GKE Autopilot cluster as the
[MCP gateway](https://github.com/bhavishyajain545/gcp-ai-mcp-gateway) (project 1), the
[LLM router](https://github.com/bhavishyajain545/gcp-ai-llm-router) (project 2) and the
[n8n hub](https://github.com/bhavishyajain545/gcp-ai-n8n-hub) (project 3).

1. **A real alert opens the incident.** A Cloud Monitoring policy (Terraform) on container restarts in `demo-apps`
   notifies a token-authenticated webhook through the Cloudflare Tunnel; the copilot opens an incident, deduplicated
   per alert, with a cooldown for the alert's own re-notifications.
2. **The copilot investigates like an on-call engineer.** Its own Keycloak service account (`service-account-copilot`,
   roles `mcp-user` + `mcp-remediator`) reads through the **MCP gateway**: pods, warning events, the failing pod's log,
   and `rollout_history` (what changed: image, command, change-cause per revision). It thinks through the **LLM door**
   (Gemini 3.8 Flash, guards, budget, cost ledger) and writes a hypothesis with evidence and confidence.
3. **A human approves the fix.** The copilot may only *request* `rollback_deployment` or `restart_deployment`
   (a CEL rule in the gateway); project 1's approval gate holds the call until an admin approves it in the console.
   The copilot waits, the approved call executes, and it verifies recovery (every replica ready) through the same tools.
4. **Postmortem draft.** Blameless Markdown from the timeline: summary, impact, timeline, root cause, detection,
   resolution, action items. Everything (alert, every tool call, the hypothesis, the approval, the fix, the
   verification) is a timeline event in Postgres, streamed live to a React UI at `incident.jainosoft.com`.

- Demo video: [`demo/demo.mp4`](demo/demo.mp4) · docs: [`docs/index.html`](docs/index.html) · **Rebuild: [`REBUILD.md`](REBUILD.md)**
- Copilot: [`copilot/agent.py`](copilot/agent.py) · API: [`copilot/app.py`](copilot/app.py) · UI: [`web/`](web/) · alert: [`terraform/main.tf`](terraform/main.tf)
- New tools in project 1: `ops-k8s_rollout_history` (read) and `ops-k8s_rollback_deployment` (destructive, gated)

## Measured (recorded run, 2026-12-01)

| | |
|---|---|
| Detect | the Cloud Monitoring alert fired **5.2 min** after the bad release (restart_count, 60 s alignment); the copilot acknowledged it in **under 1 s** |
| Diagnose | **4** read-only tool calls (pods, the failing log, rollout history, events) → a hypothesis with evidence, confidence high, and a rollback proposal **29 s** after the alert |
| Fix | the rollback waited for the admin's approval in the console; after it, every replica was ready again in **11 s**; resolved and the postmortem drafted |
| Cost | **6** model calls, **~12k** tokens, **$0.014** for the whole incident (Gemini 3.8 Flash through the door) |
| Safety | the copilot's role can only *request* restart/rollback; the approval is bound to caller + tool + arguments; a request that expires is renewed, never skipped |

## The loop

```
bad release of shop-web (drills/bad-deploy.sh)  →  pods crash-loop
Cloud Monitoring: restart_count delta > 1/min in demo-apps  →  webhook (token) → incident INC-…
copilot (service-account-copilot) through the MCP gateway:
   list_pods → pod_logs ("FATAL config: PAYMENT_API_URL is not set") → rollout_history (the newest revision added
   that start command; the previous one did not) → recent_events
   → hypothesis + evidence + confidence → proposal: rollback_deployment(demo-apps, shop-web)
gateway CEL: mcp-remediator may call rollback → server: APPROVAL REQUIRED A-… → console → an admin approves
copilot retries the same call → [approved as A-…] rolled back → verify: 2/2 ready → resolved → postmortem draft
```

## What is where

```
copilot/   agent.py (investigate → propose → wait for approval → verify → postmortem), app.py (webhook, API, SSE, OIDC), db.py
web/       React 19 + TypeScript + Tailwind 4 (incident list, live timeline, status stepper, postmortem)
terraform/ alert policy (restart_count) + webhook_tokenauth channel + log sink
k8s/       namespace incident, the copilot (1 replica; open incidents resume after a restart)
keycloak/  copilot-client.sh: client `copilot` (UI sign-in + service account), role mcp-remediator
drills/    bad-deploy.sh (break shop-web with a "release" that needs a missing env var)
deploy.sh  full | secrets | db | images TAG | app | alert | tunnel;  smoke.sh;  teardown.sh
```
