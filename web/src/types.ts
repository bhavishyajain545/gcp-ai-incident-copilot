export type User = { name: string; email: string; roles: string[] };
export type Session = { user: User | null; console: string };

export type Incident = {
  id: string; title: string; severity: string; status: string; source: string;
  opened_at: string; acknowledged_at: string | null; mitigated_at: string | null; resolved_at: string | null;
  hypothesis?: string | null; proposal?: { tool: string; args: Record<string, unknown>; reason: string } | null;
  approval_id?: string | null; approval_url?: string | null; postmortem?: string | null; resource?: Record<string, unknown>;
  model_calls: number; tool_calls: number; tokens: number; cost: number | string;
};

export type IncidentEvent = { id: number; incident_id: string; ts: string; kind: string; title: string; body: Record<string, any> };
