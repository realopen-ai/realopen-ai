export type Frequency = "once" | "daily" | "weekly";

export interface AutomationSettings {
  name: string;
  prompt: string;
  project_id: string | null;
  notify_new_findings: boolean;
  frequency: Frequency;
  starts_at: string;
  timezone: string;
}

export interface Automation extends AutomationSettings {
  id: string;
  next_run_at: string | null;
  enabled: boolean;
}

export interface AutomationRun {
  id: string;
  automation_id: string;
  name: string;
  status: "queued" | "running" | "succeeded" | "failed";
  scheduled_for: string | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
  conversation_id: string | null;
  error: string | null;
  new_findings_count: number | null;
}

interface AutomationNotification {
  response_id: string;
  conversation_id: string;
  name: string;
  count: number;
}

const path = "/api/automations";
const endpoint = (id: string) => `${path}/${encodeURIComponent(id)}`;

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(typeof payload?.detail === "string" ? payload.detail : "");
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

function json(method: string, body: object): RequestInit {
  return {
    method,
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
  };
}

export const automationsClient = {
  async list(signal: AbortSignal) {
    return (await request<{ automations: Automation[] }>(path, { signal }))
      .automations;
  },
  async notifications(signal: AbortSignal) {
    return (
      await request<{ notifications: AutomationNotification[] }>(
        `${path}/notifications`,
        { signal },
      )
    ).notifications;
  },
  history(offset: number, automationId: string, signal: AbortSignal) {
    const params = new URLSearchParams({ offset: String(offset) });
    if (automationId) params.set("automation_id", automationId);
    return request<{ runs: AutomationRun[]; more: boolean }>(
      `${path}/runs?${params}`,
      { signal },
    );
  },
  save(settings: AutomationSettings, id?: string) {
    return request<Automation>(
      id ? endpoint(id) : path,
      json(id ? "PUT" : "POST", settings),
    );
  },
  setEnabled(id: string, enabled: boolean) {
    return request<Automation>(
      `${endpoint(id)}/state`,
      json("PATCH", { enabled }),
    );
  },
  run(id: string) {
    return request<AutomationRun>(`${endpoint(id)}/runs`, { method: "POST" });
  },
  remove(id: string) {
    return request<void>(endpoint(id), { method: "DELETE" });
  },
};
