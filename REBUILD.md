# Rebuild

```bash
# 0. projects 1 and 2 running (cluster, Keycloak, Postgres, tunnel, MCP gateway with rollout_history /
#    rollback_deployment and the mcp-remediator rule, LLM door). This repo next to ../09-mcp-gateway.
./deploy.sh      # secrets → Keycloak client copilot → db → image → app → tunnel → terraform (alert + webhook)
./smoke.sh
./drills/bad-deploy.sh   # then watch https://incident.<domain>; approve the rollback in https://console.<domain>
```

## Gotchas

- **The fix must stay a request.** The copilot's service account has `mcp-remediator`, which the gateway's CEL rule
  allows only for `restart_deployment` and `rollback_deployment`; project 1's `@guarded` decorator then creates an
  approval and answers `APPROVAL REQUIRED: … /approvals/A-…`. The copilot re-sends the identical call every 8 s:
  `APPROVAL PENDING` → keep waiting, `DENIED` → hand over to a human, `[approved as A-…]` → it ran.
- **Rollback replaces the template.** A merge patch of the old pod template would keep fields the bad revision added
  and the good one lacks (the new `command`); `rollback_deployment` uses a JSON patch `replace /spec/template`, like
  `kubectl rollout undo`.
- **Strategic merge for the drill.** `kubectl patch --type merge` replaced the container list (no image → invalid);
  the default strategic merge merges containers by name.
- **Alert latency.** restart_count is sampled each minute and the policy aligns 60 s deltas: the alert fired 3 m 52 s
  after the bad release. The copilot acknowledged it in 1 s.
- **Cloud Monitoring re-notifies.** It keeps the incident open for a few minutes after the fix (metrics lag) and sends
  `closed` later. A `closed` notification only annotates the incident it belongs to; an `open` for an alert whose
  incident resolved within `REOPEN_COOLDOWN_MIN` (30) joins that incident instead of opening a new one (the first
  version opened an empty incident on `closed`, and a duplicate a few minutes after the fix).
- **The copilot is one tenant of the LLM door.** 50k tokens per hour per identity; an investigation with a postmortem
  cost about 12k tokens. A restart mid-incident resumes it, and a resumed run can hit 429 if the hour is spent.
- **Names in the postmortem.** The door's response guard masks person names (`<PERSON>`); the prompt asks for roles
  ("the on-call admin") instead.
- **Approvals expire.** Project 1's requests have a TTL; a request nobody answers expires, and the copilot's next
  identical call gets `APPROVAL REQUIRED` with a new id. The first version treated that as "still pending" and kept
  linking the dead request (an admin approving it got 409 "not pending"); the copilot now adopts the renewed request
  and says so on the timeline.
- **Demo: a comma list cannot mix CSS and `text=`.** `wait_for_selector("#username, text=Incidents")` fails at once;
  `locator("#username").or_(locator("text=Incidents"))` waits for either.
- **Timeline streaming** uses Postgres `LISTEN/NOTIFY` (`incident_events`), so the UI updates the moment the copilot
  writes an event, without polling.
