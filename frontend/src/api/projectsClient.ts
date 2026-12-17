import type { ConversationDTO } from "./client";
import type { DocumentDTO } from "./documentsClient";

export interface Project {
  id: string;
  name: string;
  instructions: string;
}

export interface ProjectDetail extends Project {
  documents: DocumentDTO[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : "");
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

function json(method: string, body: object): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

const base = "/api/projects";
const projectPath = (id: string) => `${base}/${encodeURIComponent(id)}`;

export const projectsClient = {
  async list(signal?: AbortSignal) {
    return (await request<{ projects: Project[] }>(base, { signal })).projects;
  },
  detail(id: string, signal?: AbortSignal) {
    return request<ProjectDetail>(projectPath(id), { signal });
  },
  create(settings: Omit<Project, "id">) {
    return request<Project>(base, json("POST", settings));
  },
  update(id: string, settings: Omit<Project, "id">) {
    return request<Project>(projectPath(id), json("PATCH", settings));
  },
  remove(id: string) {
    return request<void>(projectPath(id), { method: "DELETE" });
  },
  chats(id: string, offset = 0, signal?: AbortSignal) {
    return request<{ conversations: ConversationDTO[]; more: boolean }>(
      `${projectPath(id)}/conversations?offset=${offset}`,
      { signal },
    );
  },
  changeDocument(id: string, documentId: string, attach: boolean) {
    return request<void>(
      `${projectPath(id)}/documents/${encodeURIComponent(documentId)}`,
      { method: attach ? "PUT" : "DELETE" },
    );
  },
  moveChat(id: string, projectId: string | null) {
    return request<ConversationDTO>(
      `/api/conversations/${encodeURIComponent(id)}/project`,
      json("PUT", { project_id: projectId }),
    );
  },
};
