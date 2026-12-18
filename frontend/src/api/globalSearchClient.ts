export const searchKinds = [
  "chats",
  "projects",
  "documents",
  "artifacts",
  "notes",
] as const;
export type SearchKind = (typeof searchKinds)[number];

export interface SearchItem {
  id: string;
  title: string;
  project_name?: string | null;
  notebook_id?: string | null;
  snippet?: string | null;
}

export type SearchGroups = Partial<Record<SearchKind, SearchItem[]>>;

export async function searchWorkspace(
  query: string,
  kind: SearchKind | "all",
  signal: AbortSignal,
): Promise<SearchGroups> {
  const params = new URLSearchParams({ q: query });
  if (kind !== "all") params.set("kind", kind);
  const response = await fetch(`/api/search?${params}`, { signal });
  if (!response.ok) throw new Error("Global search failed.");
  return (await response.json()).groups;
}

export function searchResultPath(kind: SearchKind, item: SearchItem): string {
  const id = encodeURIComponent(item.id);
  switch (kind) {
    case "chats":
      return item.notebook_id
        ? `/learn/notebooks/${encodeURIComponent(item.notebook_id)}`
        : `/${id}`;
    case "projects":
      return `/projects/${id}`;
    case "documents":
      return `/workspace/documents?document=${id}`;
    case "artifacts":
      return `/workspace/artifacts/${id}`;
    case "notes":
      return `/learn/notes/${id}`;
  }
}
