import type { SkillInput } from "../api/skillsClient.ts";

/** Workspace files edited but not saved yet, as "workspace:path". */
export const unsavedEdits = new Map<string, string>();

/** The skill being written: it survives a visit to another page. */
export const unsavedSkill: {
  current: { id: string | null; original: string; draft: SkillInput } | null;
} = { current: null };

/** Edits of a deleted workspace can no longer be saved. */
export function forgetWorkspaceEdits(sandboxId: string) {
  for (const key of unsavedEdits.keys())
    if (key.startsWith(`${sandboxId}:`)) unsavedEdits.delete(key);
}

export const hasUnsavedWork = () =>
  unsavedEdits.size > 0 || unsavedSkill.current !== null;
