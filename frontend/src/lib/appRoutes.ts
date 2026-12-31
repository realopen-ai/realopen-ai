export type BrainTab =
  "memories" | "history" | "skills" | "tools" | "connections" | "models";
export type WorkspaceSection =
  | "images"
  | "documents"
  | "templates"
  | "generated"
  | "assets"
  | "sandboxes"
  | "artifacts";

const brainTabs = new Set<BrainTab>([
  "memories",
  "history",
  "skills",
  "tools",
  "connections",
  "models",
]);

const workspaceSections = new Set<WorkspaceSection>([
  "artifacts",
  "documents",
  "images",
  "templates",
  "generated",
  "assets",
  "sandboxes",
]);

export function isBrainRoute(pathname: string): boolean {
  return pathname === "/brain" || pathname.startsWith("/brain/");
}

export function isLearnRoute(pathname: string): boolean {
  return pathname === "/learn" || pathname.startsWith("/learn/");
}

export function isWorkspaceRoute(pathname: string): boolean {
  return pathname === "/workspace" || pathname.startsWith("/workspace/");
}

export function isAutomationsRoute(pathname: string): boolean {
  return pathname === "/automations";
}

export function isProjectsRoute(pathname: string): boolean {
  return pathname === "/projects" || pathname.startsWith("/projects/");
}

export function isStudioRoute(pathname: string): boolean {
  return pathname === "/studio" || pathname.startsWith("/studio/");
}

export function getBrainRoute(pathname: string): {
  tab: BrainTab;
  /** The tool or connection that is open. */
  itemId: string | null;
} {
  const parts = pathname.split("/").filter(Boolean);
  const candidate = parts[1] as BrainTab | undefined;
  const tab = candidate && brainTabs.has(candidate) ? candidate : "memories";
  return {
    tab,
    itemId:
      (tab === "tools" || tab === "connections") && parts[2]
        ? decodeURIComponent(parts[2])
        : null,
  };
}

export function getWorkspaceSection(pathname: string): WorkspaceSection | null {
  const candidate = pathname.split("/").filter(Boolean)[1] as
    WorkspaceSection | undefined;
  return candidate && workspaceSections.has(candidate) ? candidate : null;
}

export function brainTabPath(tab: BrainTab): string {
  return tab === "memories" ? "/brain" : `/brain/${tab}`;
}

export function workspaceSectionPath(section: WorkspaceSection): string {
  return `/workspace/${section}`;
}

/** Keep saved links from before Studio was split from the image library. */
export function legacyStudioUrl(
  pathname: string,
  search: string,
): string | null {
  const params = new URLSearchParams(search);
  return pathname === "/workspace/images" && params.has("generation")
    ? `/studio?${params}`
    : null;
}
