/** What a tool call did, more exactly than its broad type can tell. */
export type ToolActivity =
  | "plan"
  | "checks"
  | "command"
  | "project"
  | "appCheck"
  | "fileList"
  | "fileEdit"
  | "documents";

const BY_NAME: Record<string, ToolActivity> = {
  update_plan: "plan",
  run_checks: "checks",
  run_command: "command",
  scaffold_project: "project",
  scaffold_crud_app: "project",
  check_preview: "appCheck",
  list_files: "fileList",
  edit_file: "fileEdit",
  find_attachment_text: "documents",
  list_search_sources: "documents",
};

// Older saved chats have a title but no tool name.
const BY_TITLE: [string, ToolActivity][] = [
  ["Running verification", "checks"],
  ["Running tests", "checks"],
  ["Running command", "command"],
  ["Creating project", "project"],
  ["Checking frontend", "appCheck"],
  ["Listing workspace", "fileList"],
  ["Editing ", "fileEdit"],
  ["Searching documents", "documents"],
  ["Finding exact text", "documents"],
];

export function toolActivity(call: {
  type: string;
  toolName?: string;
  title?: string;
}): ToolActivity | null {
  if (!["code_exec", "file_read", "file_write"].includes(call.type))
    return null;
  if (call.toolName) return BY_NAME[call.toolName] ?? null;
  return BY_TITLE.find(([start]) => call.title?.startsWith(start))?.[1] ?? null;
}
