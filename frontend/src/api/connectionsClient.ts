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
  /** Access comes from a sign-in in the browser. */
  signed_in: boolean;
  access_ended: boolean;
  /** Where the user chooses what the app may read, if that is a page of its own. */
  repositories_url: string | null;
  enabled: boolean;
  /** Why the last check failed. */
  error: string | null;
  checked_at: string;
  /** Tools that no model could use. */
  skipped_tools: number;
  tools: ConnectionTool[];
}

export interface SignIn {
  id: string;
  /** The site where the user signs in. */
  site: string;
  /** To be opened in the user's browser. */
  open: string;
  /** What the user enters there, when the service works with a code. */
  code: string | null;
}

export type SignInState =
  | { state: "waiting" }
  | { state: "done"; connection: Connection }
  | { state: "failed"; error: string };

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
  }) => request<Connection | { sign_in: string }>("", "POST", input),
  startSignIn: (input: { name: string; url: string; language: string }) =>
    request<SignIn>("/sign-in", "POST", {
      ...input,
      origin: window.location.origin,
    }),
  signInAgain: (id: string, language: string) =>
    request<SignIn>(`/${id}/sign-in`, "POST", {
      language,
      origin: window.location.origin,
    }),
  signInState: (id: string) => request<SignInState>(`/sign-in/${id}`),
  leaveSignIn: (id: string) => request<void>(`/sign-in/${id}`, "DELETE"),
  update: (id: string, changes: { name?: string; enabled?: boolean }) =>
    request<Connection>(`/${id}`, "PATCH", changes),
  changeKey: (id: string, key: string | null, key_header: string) =>
    request<Connection>(`/${id}/key`, "PUT", { key, key_header }),
  check: (id: string) => request<Connection>(`/${id}/check`, "POST"),
  setPermission: (id: string, tools: string[], permission: ToolPermission) =>
    request<Connection>(`/${id}/permission`, "PUT", { tools, permission }),
  remove: (id: string) => request<void>(`/${id}`, "DELETE"),
};
