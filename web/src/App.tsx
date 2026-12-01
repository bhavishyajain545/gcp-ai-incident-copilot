import { KeyRound, Moon, Siren, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { getSession, listIncidents, pageCopilot, since } from "./api";
import { IncidentView, statusTone } from "./components/IncidentView";
import { Badge, Code, Spinner, fmtUsd } from "./components/ui";
import type { Incident, Session } from "./types";

function useRoute(): [string, (p: string) => void] {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const f = () => setPath(window.location.pathname);
    window.addEventListener("popstate", f);
    return () => window.removeEventListener("popstate", f);
  }, []);
  return [path, (p: string) => { window.history.pushState({}, "", p); setPath(p); }];
}

export default function App() {
  const [session, setSession] = useState<Session | undefined>();
  const [theme, setTheme] = useState<"dark" | "light">(() => { try { return localStorage.getItem("theme") === "light" ? "light" : "dark"; } catch { return "dark"; } });
  const [path, go] = useRoute();
  useEffect(() => { document.documentElement.classList.toggle("dark", theme === "dark"); try { localStorage.setItem("theme", theme); } catch { /* */ } }, [theme]);
  useEffect(() => { getSession().then(setSession).catch(() => setSession({ user: null, console: "" })); }, []);

  if (!session) return <div className="grid h-full place-items-center text-mut">loading…</div>;
  if (!session.user) {
    return (
      <div className="grid h-full place-items-center p-6">
        <div className="rise w-full max-w-[520px] rounded-2xl border border-line bg-card p-8">
          <div className="flex items-center gap-3"><Siren className="h-6 w-6 text-warn" /><h1 className="m-0 text-2xl font-semibold">Incident copilot</h1></div>
          <p className="text-soft">Alerts open incidents; the copilot investigates through the MCP gateway, proposes a fix, waits for a human to approve it, verifies recovery and drafts the postmortem.</p>
          <a href="/login" className="inline-flex items-center gap-2 rounded-xl bg-acc px-5 py-2.5 font-semibold text-white no-underline"><KeyRound className="h-4 w-4" /> Sign in with Keycloak</a>
        </div>
      </div>
    );
  }
  const m = path.match(/^\/incidents\/([A-Z0-9-]+)/);
  return (
    <div className="min-h-full bg-bg">
      <header className="flex items-center gap-3 border-b border-line bg-side px-5 py-3">
        <button onClick={() => go("/")} className="flex items-center gap-2 text-[16px] font-semibold text-fg"><Siren className="h-5 w-5 text-warn" /> Incident copilot</button>
        <span className="text-[12px] text-mut">AI platform · project 4</span>
        <span className="ml-auto text-[13px] text-soft">{session.user.name} {session.user.roles.map((r) => <Badge key={r} tone={r === "mcp-admin" ? "vio" : "acc"} className="ml-1">{r}</Badge>)}</span>
        <button className="rounded-lg p-1.5 text-mut hover:text-fg" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="theme">{theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}</button>
        <a href="/logout" className="text-[13px] text-mut">sign out</a>
      </header>
      {m ? <IncidentView id={m[1]} onBack={() => go("/")} consoleUrl={session.console} /> : <List go={go} admin={session.user.roles.includes("mcp-admin")} />}
    </div>
  );
}

function List({ go, admin }: { go: (p: string) => void; admin: boolean }) {
  const [rows, setRows] = useState<Incident[] | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const load = () => listIncidents().then(setRows).catch(() => setRows([]));
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  async function page() {
    setBusy(true);
    try {
      const r = await pageCopilot({ namespace: "demo-apps", title: "Manual page: shop-web looks unhealthy", note: "paged from the UI" });
      go(`/incidents/${r.incident}`);
    } finally { setBusy(false); }
  }
  return (
    <div className="mx-auto max-w-[1180px] px-5 py-6">
      <div className="mb-4 flex items-center gap-3">
        <h1 className="m-0 text-[22px] font-semibold tracking-tight">Incidents</h1>
        <span className="text-[13px] text-mut">opened by Cloud Monitoring alerts (webhook) or paged by an admin</span>
        {admin && <button onClick={page} disabled={busy} className="ml-auto inline-flex items-center gap-2 rounded-xl border border-line bg-card px-3 py-1.5 text-[13px] text-soft hover:text-fg">{busy ? <Spinner /> : <Siren className="h-4 w-4 text-warn" />} Page the copilot</button>}
      </div>
      {rows === null ? <div className="text-mut">loading…</div> : rows.length === 0 ? <div className="rounded-xl border border-line bg-card p-6 text-mut">No incidents. Quiet is good.</div> : (
        <div className="overflow-hidden rounded-2xl border border-line">
          <table className="w-full border-collapse text-[14px]">
            <thead><tr className="bg-side text-left text-[12px] uppercase tracking-wider text-mut">{["incident", "title", "status", "opened", "to mitigate", "copilot"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} onClick={() => go(`/incidents/${r.id}`)} className="cursor-pointer border-t border-line bg-card hover:bg-user/40">
                  <td className="px-3 py-2.5"><Code>{r.id}</Code></td>
                  <td className="px-3 py-2.5">{r.title}<div className="text-[12px] text-mut">via {r.source}</div></td>
                  <td className="px-3 py-2.5"><Badge tone={statusTone(r.status)}>{r.status.replace("_", " ")}</Badge></td>
                  <td className="px-3 py-2.5 text-[13px] text-soft">{new Date(r.opened_at).toLocaleString("en-GB", { timeZone: "Asia/Kolkata" })}</td>
                  <td className="px-3 py-2.5 text-[13px]">{r.mitigated_at ? since(r.opened_at, r.mitigated_at) : "—"}</td>
                  <td className="px-3 py-2.5 text-[12.5px] text-mut">{r.model_calls} model · {r.tool_calls} tool · {fmtUsd(Number(r.cost))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
