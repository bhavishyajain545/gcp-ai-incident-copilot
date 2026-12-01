import clsx from "clsx";
import { AlertTriangle, Bell, CheckCircle2, ChevronRight, FileText, Lightbulb, Play, ShieldCheck, Stethoscope, Wrench } from "lucide-react";
import type { IncidentEvent } from "../types";
import { Badge, Code } from "./ui";

const ICON: Record<string, { icon: React.ReactNode; tone: string }> = {
  alert: { icon: <Bell className="h-4 w-4" />, tone: "text-bad" },
  status: { icon: <Play className="h-4 w-4" />, tone: "text-acc" },
  tool: { icon: <Wrench className="h-4 w-4" />, tone: "text-acc" },
  hypothesis: { icon: <Lightbulb className="h-4 w-4" />, tone: "text-vio" },
  proposal: { icon: <Stethoscope className="h-4 w-4" />, tone: "text-warn" },
  approval: { icon: <ShieldCheck className="h-4 w-4" />, tone: "text-warn" },
  action: { icon: <CheckCircle2 className="h-4 w-4" />, tone: "text-ok" },
  verify: { icon: <CheckCircle2 className="h-4 w-4" />, tone: "text-ok" },
  postmortem: { icon: <FileText className="h-4 w-4" />, tone: "text-vio" },
  error: { icon: <AlertTriangle className="h-4 w-4" />, tone: "text-bad" },
};

function time(ts: string) {
  return new Date(ts).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function Body({ e }: { e: IncidentEvent }) {
  const b = e.body || {};
  if (e.kind === "tool") {
    const short = e.title.replace(/^ops-(k8s|cloud|db)_/, "");
    return (
      <details className="group mt-1 rounded-lg border border-line bg-side open:bg-card">
        <summary className="flex cursor-pointer items-center gap-2 px-2.5 py-1.5 font-mono text-[12.5px] text-soft marker:content-none">
          <ChevronRight className="h-3.5 w-3.5 text-mut transition-transform group-open:rotate-90" />
          <span className="min-w-0 flex-1 truncate"><b className="font-semibold">{short}</b>({Object.entries(b.args || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")})</span>
          <span className="text-mut">{b.ms} ms</span>
        </summary>
        <pre className="m-0 max-h-[220px] overflow-auto border-t border-line px-2.5 py-2 text-[12px] whitespace-pre-wrap text-soft">{String(b.result || "")}</pre>
      </details>
    );
  }
  if (e.kind === "hypothesis") {
    return (
      <div className="mt-1 rounded-xl border border-vio/40 bg-vio/10 px-3 py-2">
        <div className="text-[14.5px] text-fg">{e.title}</div>
        {Array.isArray(b.evidence) && <ul className="mt-1.5 mb-0 list-disc pl-5 text-[13px] text-soft">{b.evidence.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>}
        <div className="mt-1.5 flex flex-wrap gap-2 text-[12px] text-mut">{b.impact && <span>impact: <b className="text-fg">{b.impact}</b></span>}{b.confidence && <Badge tone="vio">confidence {b.confidence}</Badge>}</div>
      </div>
    );
  }
  if (e.kind === "proposal") {
    return <div className="mt-1 text-[13px] text-soft"><Code>{b.tool}({Object.entries(b.args || {}).map(([k, v]) => `${k}=${v}`).join(", ")})</Code> <span className="ml-1">{e.title}</span></div>;
  }
  if (e.kind === "approval" && b.url) {
    return <div className="mt-1 text-[13px] text-soft">request <Code>{b.approval_id}</Code> · <a className="text-acc" href={b.url} target="_blank" rel="noreferrer">open in the approvals console</a></div>;
  }
  if (e.kind === "alert") {
    return <div className="mt-1 text-[13px] text-soft">{b.summary || b.note || ""} {b.labels?.namespace_name && <Badge tone="bad">ns {b.labels.namespace_name}</Badge>}</div>;
  }
  if (e.kind === "action" || e.kind === "verify") {
    return <div className="mt-1 font-mono text-[12.5px] text-soft">{b.result || b.state || ""}</div>;
  }
  if (e.kind === "error") {
    return <div className="mt-1 font-mono text-[12px] text-bad">{b.detail || b.result || ""}</div>;
  }
  if (e.kind === "status" && b.identity) {
    return <div className="mt-1 text-[12.5px] text-mut">as <Code>{b.identity}</Code> · model <Code>{b.model}</Code></div>;
  }
  return null;
}

export function Timeline({ events }: { events: IncidentEvent[] }) {
  return (
    <ol className="relative m-0 list-none p-0">
      {events.map((e, i) => {
        const k = ICON[e.kind] || ICON.status;
        return (
          <li key={e.id} className="rise relative flex gap-3 pb-4">
            {i < events.length - 1 && <span className="absolute top-7 bottom-0 left-[15px] w-px bg-line" />}
            <span className={clsx("relative z-10 grid h-8 w-8 shrink-0 place-items-center rounded-full border border-line bg-card", k.tone)}>{k.icon}</span>
            <div className="min-w-0 flex-1 pt-1">
              <div className="flex items-baseline gap-2">
                <span className="font-mono text-[12px] text-mut">{time(e.ts)}</span>
                <span className={clsx("text-[14px]", e.kind === "hypothesis" ? "text-vio" : "text-fg", e.kind !== "tool" && "font-semibold")}>
                  {e.kind === "tool" ? "tool call" : e.kind === "hypothesis" ? "hypothesis" : e.title}
                </span>
              </div>
              <Body e={e} />
            </div>
          </li>
        );
      })}
    </ol>
  );
}
