import type { Incident, IncidentEvent, Session } from "./types";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "content-type": "application/json" }, ...init });
  if (!r.ok) {
    let t = await r.text();
    try { t = JSON.parse(t).detail ?? t; } catch { /* text */ }
    throw new Error(String(t).slice(0, 300));
  }
  return r.json() as Promise<T>;
}

export const getSession = () => api<Session>("/api/session");
export const listIncidents = () => api<Incident[]>("/api/incidents");
export const getIncident = (id: string) => api<{ incident: Incident; events: IncidentEvent[] }>(`/api/incidents/${id}`);
export const pageCopilot = (b: { namespace: string; title: string; note: string }) =>
  api<{ incident: string; created: boolean }>("/api/incidents", { method: "POST", body: JSON.stringify(b) });

/** Live timeline: server-sent events (EventSource reconnects by itself). */
export function streamIncident(id: string, after: number, onData: (d: { events: IncidentEvent[]; incident: Incident }) => void): () => void {
  const es = new EventSource(`/api/incidents/${id}/stream?after=${after}`);
  es.onmessage = (e) => { try { onData(JSON.parse(e.data)); } catch { /* keep going */ } };
  return () => es.close();
}

export function since(a?: string | null, b?: string | null): string {
  if (!a) return "—";
  const ms = (b ? new Date(b).getTime() : Date.now()) - new Date(a).getTime();
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 90 ? `${s} s` : s < 5400 ? `${Math.floor(s / 60)} m ${s % 60} s` : `${(s / 3600).toFixed(1)} h`;
}
