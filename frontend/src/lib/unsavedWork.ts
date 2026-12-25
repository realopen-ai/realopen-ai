import { chatDrafts } from "./chatDrafts.ts";
import type { SkillInput } from "../api/skillsClient.ts";
import type { SubtitleCue } from "./subtitleCues.ts";

/** Workspace files edited but not saved yet, as "workspace:path". */
export const unsavedEdits = new Map<string, string>();

/** The skill being written: it survives a visit to another page. */
export const unsavedSkill: {
  current: { id: string | null; original: string; draft: SkillInput } | null;
} = { current: null };

/** Changes left without saving, by note. They come back with the note. */
export const unsavedNotes = new Map<
  string,
  { title: string; content: string }
>();

/** Unsaved text or subtitles, by transcript, with the version they change. */
export const unsavedTranscripts = new Map<
  string,
  { base: string; text?: string; cues?: SubtitleCue[] }
>();

/** The unsaved changes of a transcript, unless it was changed since. */
export function transcriptDraft(id: string, base: string) {
  const draft = unsavedTranscripts.get(id);
  return draft?.base === base ? draft : undefined;
}

/** Unsaved content of other forms, with the version it changes. */
export const unsavedForms = new Map<
  string,
  { base: string; content: string }
>();

/** What was left in a form, unless the saved version changed since. */
export function formDraft<T>(key: string, base: string): T | undefined {
  const draft = unsavedForms.get(key);
  return draft?.base === base ? (JSON.parse(draft.content) as T) : undefined;
}

/** Edits of a deleted workspace can no longer be saved. */
export function forgetWorkspaceEdits(sandboxId: string) {
  for (const key of unsavedEdits.keys())
    if (key.startsWith(`${sandboxId}:`)) unsavedEdits.delete(key);
}

export const hasUnsavedWork = () =>
  unsavedEdits.size > 0 ||
  chatDrafts.hasAttachments() ||
  unsavedForms.size > 0 ||
  unsavedNotes.size > 0 ||
  unsavedTranscripts.size > 0 ||
  unsavedSkill.current !== null;
