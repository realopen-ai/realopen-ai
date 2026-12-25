import { textDirection } from "@/lib/textDirection";
import { useState } from "react";
import type { Automation, AutomationSettings } from "@/api/automationsClient";
import type { Project } from "@/api/projectsClient";
import { Button } from "@/components/ui/button";
import {
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogTitle,
} from "@/components/ui/dialog";
import { formDraft, unsavedForms } from "@/lib/unsavedWork";
import { useKeepDraft } from "@/lib/useKeepDraft";
import { useT } from "@/store/settingsStore";

const input =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm";
const frequencies = ["once", "daily", "weekly"] as const;

function initialSettings(): AutomationSettings {
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  tomorrow.setHours(9, 0, 0, 0);
  const local = new Date(
    tomorrow.getTime() - tomorrow.getTimezoneOffset() * 60000,
  );
  return {
    name: "",
    prompt: "",
    notify_new_findings: false,
    project_id: null,
    frequency: "once",
    starts_at: local.toISOString().slice(0, 16),
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  };
}

export const automationDraftKey = (id?: string) => `automation:${id ?? "new"}`;

/** Closing it by accident keeps what was typed; "Cancel" discards it. */
export function AutomationEditor({
  automation,
  projects,
  busy,
  error,
  onClose,
  onSave,
}: {
  automation?: Automation;
  projects: Project[];
  busy: boolean;
  error: string;
  onClose: () => void;
  onSave: (settings: AutomationSettings) => void;
}) {
  const t = useT();
  const [original] = useState<AutomationSettings>(() =>
    automation
      ? {
          name: automation.name,
          prompt: automation.prompt,
          notify_new_findings: automation.notify_new_findings ?? false,
          project_id: automation.project_id,
          frequency: automation.frequency,
          starts_at: automation.starts_at,
          timezone: automation.timezone,
        }
      : initialSettings(),
  );
  const key = automationDraftKey(automation?.id);
  // The suggested date of a new automation moves: it is not a version.
  const base = automation ? JSON.stringify(original) : "";
  const [draft, setDraft] = useState<AutomationSettings>(
    () => formDraft(key, base) ?? original,
  );
  useKeepDraft(
    key,
    base,
    draft,
    JSON.stringify(draft) !== JSON.stringify(original),
  );
  const missingProject =
    draft.project_id &&
    !projects.some((project) => project.id === draft.project_id);

  return (
    <DialogContent className="max-h-[90dvh] max-w-lg overflow-y-auto">
      <DialogTitle className="pe-8 text-base font-semibold">
        {t(automation ? "automations.edit" : "automations.create")}
      </DialogTitle>
      <DialogDescription className="mt-1 text-xs text-muted-foreground">
        {t("automations.modelHelp")} {t("automations.toolsHelp")}
      </DialogDescription>
      <form
        className="mt-4 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) onSave(draft);
        }}
      >
        <fieldset disabled={busy} className="space-y-3">
          <label className="block space-y-1.5 text-sm">
            <span>{t("automations.name")}</span>
            <input
              className={input}
              required
              maxLength={120}
              value={draft.name}
              onChange={(event) =>
                setDraft({ ...draft, name: event.target.value })
              }
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span>{t("automations.prompt")}</span>
            <textarea
              dir={textDirection(draft.prompt)}
              className={`${input} min-h-24 resize-y`}
              required
              maxLength={8000}
              value={draft.prompt}
              onChange={(event) =>
                setDraft({ ...draft, prompt: event.target.value })
              }
            />
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-0.5 size-4"
              checked={draft.notify_new_findings}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  notify_new_findings: event.target.checked,
                })
              }
            />
            <span>
              {t("automations.notifyNewFindings")}
              <span className="mt-1 block text-xs text-muted-foreground">
                {t("automations.notifyNewFindingsHint")}
              </span>
            </span>
          </label>
          <label className="block space-y-1.5 text-sm">
            <span>{t("projects.openProject")}</span>
            <select
              className={input}
              value={draft.project_id ?? ""}
              onChange={(event) =>
                setDraft({ ...draft, project_id: event.target.value || null })
              }
            >
              <option value="">{t("projects.noProject")}</option>
              {missingProject && (
                <option value={draft.project_id!} disabled>
                  {t("automations.errors.project_unavailable")}
                </option>
              )}
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name}
                </option>
              ))}
            </select>
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1.5 text-sm">
              <span>{t("automations.repeat")}</span>
              <select
                className={input}
                value={draft.frequency}
                onChange={(event) => {
                  const frequency = frequencies.find(
                    (value) => value === event.target.value,
                  );
                  if (frequency) setDraft({ ...draft, frequency });
                }}
              >
                {frequencies.map((frequency) => (
                  <option key={frequency} value={frequency}>
                    {t(`automations.${frequency}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1.5 text-sm">
              <span>{t("automations.firstRun")}</span>
              <input
                className={input}
                type="datetime-local"
                step="1"
                required
                value={draft.starts_at}
                onChange={(event) =>
                  setDraft({ ...draft, starts_at: event.target.value })
                }
              />
            </label>
          </div>
          <label className="block space-y-1.5 text-sm">
            <span>{t("automations.timezone")}</span>
            <input
              className={input}
              required
              maxLength={128}
              value={draft.timezone}
              onChange={(event) =>
                setDraft({ ...draft, timezone: event.target.value })
              }
            />
          </label>
        </fieldset>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={() => {
              unsavedForms.delete(key);
              onClose();
            }}
          >
            {t("common.cancel")}
          </Button>
          <Button
            type="submit"
            disabled={
              busy ||
              !draft.name.trim() ||
              !draft.prompt.trim() ||
              !!missingProject
            }
          >
            {t("projects.save")}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
