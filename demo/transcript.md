# Demo transcript: demo

## 00:00  Architecture

Project four of the series: an incident copilot. A Cloud Monitoring alert on container restarts calls a webhook and opens an incident. The copilot has its own Keycloak identity with two roles: read the platform through the MCP gateway, and request, only request, a restart or a rollback. It thinks through the LLM door with Gemini, investigates like an on-call engineer, writes a hypothesis with evidence, and proposes a fix. Project one's approval gate holds the fix until an admin approves it; then the copilot executes it, verifies recovery, and drafts the postmortem. Every step is a timeline event in Postgres, streamed live to the incident page.

## 00:44  The bad release

The drill: a release of shop-web whose new start command needs a payment URL nobody configured. The pipeline writes its change-cause, the pods start, exit with a fatal config error, and crash-loop. Both replicas are down.

## 01:00  The alert

Nobody pages anyone. Cloud Monitoring sees the restarts climbing, the policy fires, its webhook reaches the copilot through the tunnel, and an incident opens on its own.

## 01:12  The investigation

The copilot acknowledges within a second and starts reading, one tool per step, under its own identity: the pods and their restarts, the failing pod's log with the fatal message, the rollout history with what changed between the newest revision and the one before, and the warning events. Twenty seconds later it has a hypothesis with evidence and confidence, and a proposal: roll shop-web back.

## 01:40  A human decides

That proposal is only a request. The gateway lets this role ask for a rollback, and project one's gate answers: approval required. The incident page links to the request. The on-call admin reads the evidence in the console, adds a reason, and approves.

## 01:59  Recovery and postmortem

The copilot was re-sending the same call; this time it runs. The previous revision's pod template replaces the bad one, the copilot watches until every replica is ready, and resolves the incident. Then it drafts the postmortem from the timeline: summary, impact, a timeline table, root cause, detection, resolution and action items, for a person to edit.

## 02:32  Wrap-up

In the repository: the copilot and its API, the React timeline, the Terraform alert, the two new tools in project one with the remediator rule, the drill, and the lessons. The pattern is least privilege for an agent: it can read, reason and ask, and a person decides. Next in the series: durable workflows with Temporal. Thanks for watching.
