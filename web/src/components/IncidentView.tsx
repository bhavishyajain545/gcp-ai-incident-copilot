import clsx from "clsx";
import { ArrowLeft, Clock, ExternalLink, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { getIncident, since, streamIncident } from "../api";
import type { Incident, IncidentEvent } from "../types";
import { Markdown } from "./Markdown";
import { Timeline } from "./Timeline";
import { Badge, Code, fmtUsd } from "./ui";

const STEPS = [
  { key: "detected", label: "Detected" },
  { key: "ack", label: "Acknowledged" },
  { key: "hyp", label: "Hypothesis" },
  { key: "appr", label: "Approval" },
  { key: "mit", label: "Mitigated" },
  { key: "res", label: "Resolved" },
];

export function statusTone(s: string): "ok" | "warn" | "bad" | "vio" | "acc" | "mut" {
  if (s === "resolved") return "ok";
  if (s === "awaiting_approval" || s === "mitigating") return "warn";
  if (s === "needs_human") return "bad";
  if (s === "investigating" || s === "proposing") return "vio";
  return "acc";
}

function reached(inc: Incident, events: IncidentEvent[]): number {
  if (inc.resolved_at) return 6;
  if (inc.mitigated_at) return 5;
  if (inc.status === "awaiting_approval") return 4;
  if (events.some((e) => e.kind === "hypothesis")) return 3;
  if (inc.acknowledged_at) return 2;
  return 1;
}

export function IncidentView({ id, onBack, consoleUrl }: { id: string; onBack: () => void; consoleUrl: string }) {
  const [inc, setInc] = useState<Incident | null>(null);
  const [events, setEvents] = useState<IncidentEvent[]>([]);
  const [, tick] = useState(0);

  useEffect(() => {
    let stop = () => {};
    getIncident(id).then((d) => {
      setInc(d.incident);
      setEvents(d.events);
      const last = d.events.length ? d.events[d.events.length - 1].id : 0;
      stop = streamIncident(id, last, (s) => {
        setInc(s.incident);
        setEvents((old) => [...old, ...s.events.filter((e) => !old.some((o) => o.id === e.id))]);
      });
    });
    const t = setInterval(() => tick((x) => x + 1), 1000);
    return () => { stop(); clearInterval(t); };
  }, [id]);

  if (!inc) return <div className="p-8 text-mut">loading…</div>;
  const n = reached(inc, events);
  const end = inc.resolved_at;
  return (
    <div className="mx-auto max-w-[1180px] px-5 py-5">
      <button onClick={onBack} className="mb-3 inline-flex items-center gap-1.5 text-[13px] text-mut hover:text-fg"><ArrowLeft className="h-4 w-4" /> all incidents</button>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Code>{inc.id}</Code><Badge tone="bad">{inc.severity}</Badge><Badge tone={statusTone(inc.status)}>{inc.status.replace("_", " ")}</Badge>
            <span className="text-[12.5px] text-mut">via {inc.source}</span>
          </div>
          <h1 className="mt-2 mb-0 text-[22px] leading-tight font-semibold tracking-tight">{inc.title}</h1>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {[["time to acknowledge", since(inc.opened_at, inc.acknowledged_at)], ["time to mitigate", since(inc.opened_at, inc.mitigated_at || (end ? inc.mitigated_at : null) || undefined)],
            ["open for", since(inc.opened_at, end)], ["copilot cost", `${inc.model_calls} calls · ${fmtUsd(Number(inc.cost))}`]].map(([l, v]) => (
            <div key={l} className="rounded-xl border border-line bg-card px-3 py-2">
              <div className="text-[11px] uppercase tracking-wider text-mut">{l}</div>
              <div className="text-[15px] font-semibold">{v}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="mt-4 flex items-center gap-1 overflow-x-auto rounded-xl border border-line bg-card p-2">
        {STEPS.map((s, i) => (
          <div key={s.key} className="flex items-center gap-1">
            <span className={clsx("rounded-lg px-3 py-1.5 text-[13px] whitespace-nowrap", i < n ? "bg-ok/15 text-ok" : i === n ? "bg-warn/15 text-warn" : "text-mut")}>{s.label}</span>
            {i < STEPS.length - 1 && <span className={clsx("h-px w-6", i < n - 1 ? "bg-ok" : "bg-line")} />}
          </div>
        ))}
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <section className="rounded-2xl border border-line bg-side p-4">
          <h2 className="mt-0 mb-3 flex items-center gap-2 text-[13px] font-medium uppercase tracking-wider text-mut"><Clock className="h-4 w-4" /> timeline · live</h2>
          <Timeline events={events} />
        </section>
        <aside className="flex flex-col gap-4">
          {inc.status === "awaiting_approval" && inc.approval_url && (
            <div className="rise rounded-2xl border border-warn/50 bg-warn/10 p-4">
              <div className="flex items-center gap-2 font-semibold text-warn"><ShieldCheck className="h-4 w-4" /> a human decides</div>
              <p className="mt-1.5 mb-2 text-[13.5px] text-soft">The copilot asked for <Code>{inc.proposal?.tool?.replace("ops-k8s_", "")}</Code>. Project 1's approval gate holds the call until an admin approves it.</p>
              <a href={inc.approval_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-lg bg-warn px-3 py-1.5 text-[13px] font-semibold text-black no-underline">Open {inc.approval_id} in the console <ExternalLink className="h-3.5 w-3.5" /></a>
            </div>
          )}
          {inc.hypothesis && (
            <div className="rounded-2xl border border-line bg-card p-4">
              <div className="text-[11px] uppercase tracking-wider text-mut">hypothesis</div>
              <p className="mt-1 mb-0 text-[14px]">{inc.hypothesis}</p>
              {inc.proposal && <div className="mt-2 text-[13px] text-soft">proposed fix: <Code>{inc.proposal.tool?.replace("ops-k8s_", "")}({Object.values(inc.proposal.args || {}).join(", ")})</Code></div>}
            </div>
          )}
          <div className="rounded-2xl border border-line bg-card p-4 text-[13px] text-soft">
            <div className="text-[11px] uppercase tracking-wider text-mut">how the copilot works</div>
            <p className="mt-1 mb-0">Keycloak service account <Code>service-account-copilot</Code>: reads through the MCP gateway, thinks through the LLM door, and may only <i>request</i> a restart or rollback; {consoleUrl ? <a className="text-acc" href={`${consoleUrl}/approvals`} target="_blank" rel="noreferrer">an admin approves</a> : "an admin approves"} every one.</p>
            <p className="mt-2 mb-0">{inc.tool_calls} tool calls · {inc.tokens.toLocaleString()} tokens</p>
          </div>
        </aside>
      </div>

      {inc.postmortem && (
        <section className="rise mt-4 rounded-2xl border border-line bg-side p-5">
          <h2 className="mt-0 mb-3 text-[13px] font-medium uppercase tracking-wider text-mut">postmortem draft · written by the copilot, for a human to edit</h2>
          <Markdown text={inc.postmortem} />
        </section>
      )}
    </div>
  );
}
