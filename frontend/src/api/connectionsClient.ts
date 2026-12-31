/** Services connected over MCP, whose tools the agent can use. */

export type ToolPermission = "ask" | "allowed" | "off";

export interface ConnectionTool {
  /** Changes whenever the service changes the tool. */
  id: string;
  name: string;
  title: string;
  description: string;
  /** What the service says about its own tool; nothing checks it. */
  read_only: boolean;
  /** It was allowed, then the service changed it. */
  changed: boolean;
  permission: ToolPermission;
}

export interface Connection {
  id: string;
  name: string;
  url: string;
  key_header: string;
  has_key: boolean;
  enabled: boolean;
  /** Why the last check failed. */
  error: string | null;
  checked_at: string;
  /** Tools that no model could use. */
  skipped_tools: number;
  tools: ConnectionTool[];
}

export const DEFAULT_KEY_HEADER = "Authorization";

async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch(`/api/connections${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw new Error(
      typeof detail === "string" ? detail : `HTTP ${response.status}`,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const connectionsClient = {
  list: async () =>
    (await request<{ connections: Connection[] }>("")).connections,
  add: (input: {
    name: string;
    url: string;
    key: string | null;
    key_header: string;
  }) => request<Connection>("", "POST", input),
  update: (id: string, changes: { name?: string; enabled?: boolean }) =>
    request<Connection>(`/${id}`, "PATCH", changes),
  changeKey: (id: string, key: string | null, key_header: string) =>
    request<Connection>(`/${id}/key`, "PUT", { key, key_header }),
  check: (id: string) => request<Connection>(`/${id}/check`, "POST"),
  setPermission: (id: string, tools: string[], permission: ToolPermission) =>
    request<Connection>(`/${id}/permission`, "PUT", { tools, permission }),
  remove: (id: string) => request<void>(`/${id}`, "DELETE"),
};
