import { Select } from "@/components/ui/select";
import { errorText } from "@/lib/errorText";
import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Play, Plus } from "lucide-react";
import { Link } from "react-router-dom";
import {
  automationsClient,
  type Automation,
  type AutomationRun,
} from "@/api/automationsClient";
import { projectsClient, type Project } from "@/api/projectsClient";
import { MobileMenuButton } from "@/components/layout/Sidebar";
import { AutomationEditor, automationDraftKey } from "./AutomationEditor";
import { unsavedForms } from "@/lib/unsavedWork";
import { Button } from "@/components/ui/button";
import {
  cardClass,
  PageContainer,
  PageHeader,
} from "@/components/ui/primitives";
import { Dialog } from "@/components/ui/dialog";
import { confirmDialog } from "@/lib/appDialogs";
import { useT } from "@/store/settingsStore";
import { formatDateTime } from "@/lib/format";

const card = `${cardClass} space-y-4 p-4`;
const PAGE_SIZE = 30;

function RunRow({ run }: { run: AutomationRun }) {
  const t = useT();
  const error =
    run.error &&
    [
      "interrupted",
      "stopped",
      "project_unavailable",
      "timed_out",
      "generation_failed",
      "verification_failed",
    ].includes(run.error)
      ? t(`automations.errors.${run.error}`)
      : "";
  return (
    <li className="space-y-1.5 py-3">
      <div className="flex items-baseline justify-between gap-3">
        <p className="min-w-0 break-words text-sm font-medium">{run.name}</p>
        <span className="shrink-0 text-xs text-muted-foreground">
          {t(`automations.status.${run.status}`)}
        </span>
      </div>
      <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <div className="flex gap-1">
          <dt>
            {t(
              run.scheduled_for
                ? "automations.scheduled"
                : "automations.manual",
            )}
          </dt>
          <dd>{formatDateTime(run.scheduled_for ?? run.queued_at)}</dd>
        </div>
        {run.started_at && (
          <div className="flex gap-1">
            <dt>{t("automations.started")}</dt>
            <dd>{formatDateTime(run.started_at)}</dd>
          </div>
        )}
      </dl>
      {run.new_findings_count != null && (
        <p className="text-xs text-muted-foreground">
          {t(
            run.new_findings_count === 0
              ? "automations.noNewFindings"
              : run.new_findings_count === 1
                ? "automations.oneNewFinding"
                : "automations.newFindings",
            { count: run.new_findings_count },
          )}
        </p>
      )}
      {error && <p className="text-xs text-danger">{error}</p>}
      {run.conversation_id && (
        <Button asChild size="xs" variant="outline">
          <Link to={`/${run.conversation_id}`}>
            {t(
              run.status === "running"
                ? "automations.openLiveChat"
                : "automations.openChat",
            )}
          </Link>
        </Button>
      )}
    </li>
  );
}

export function AutomationsPage() {
  const t = useT();
  const [items, setItems] = useState<Automation[] | null>(null);
  const [runs, setRuns] = useState<AutomationRun[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [editor, setEditor] = useState<Automation | "new" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editError, setEditError] = useState("");
  const [pollError, setPollError] = useState(false);
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const refresh = () => setRevision((value) => value + 1);
    window.addEventListener("realopen-automation-chats", refresh);
    return () =>
      window.removeEventListener("realopen-automation-chats", refresh);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const [list, history] = await Promise.all([
          automationsClient.list(controller.signal),
          automationsClient.history(offset, filter, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        setItems(list);
        setRuns(history.runs);
        setMore(history.more);
        setPollError(false);
      } catch {
        if (!controller.signal.aborted) setPollError(true);
      } finally {
        if (!controller.signal.aborted)
          timer = setTimeout(() => void refresh(), 3000);
      }
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [filter, offset, revision]);

  useEffect(() => {
    const controller = new AbortController();
    void projectsClient
      .list(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setProjects(result);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  async function act(action: () => Promise<unknown>, editing = false) {
    setBusy(true);
    const reportError = editing ? setEditError : setError;
    reportError("");
    try {
      await action();
      setRevision((value) => value + 1);
      if (editing) setEditor(null);
    } catch (cause) {
      reportError(errorText(cause, t("automations.actionError")));
    } finally {
      setBusy(false);
    }
  }

  function edit(value: Automation | "new") {
    setEditError("");
    setEditor(value);
  }

  async function remove(item: Automation) {
    if (
      !(await confirmDialog(t("automations.deleteConfirm"), {
        danger: true,
        confirmLabel: t("automations.delete"),
      }))
    )
      return;
    await act(async () => {
      await automationsClient.remove(item.id);
      unsavedForms.delete(automationDraftKey(item.id));
      if (filter === item.id) setFilter("");
      setOffset(0);
    });
  }

  return (
    <PageContainer className="space-y-5">
      <PageHeader
        title={t("automations.title")}
        description={t("automations.description")}
        leading={<MobileMenuButton />}
        actions={
          <Button disabled={busy} onClick={() => edit("new")}>
            <Plus />
            {t("automations.create")}
          </Button>
        }
      />
      {(error || pollError) && (
        <p role="alert" className="text-sm text-danger">
          {error || t("automations.loadError")}
        </p>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section className={card}>
          <h2 className="text-sm font-medium">{t("automations.schedules")}</h2>
          <p className="text-xs text-muted-foreground">
            {t("automations.scheduleHelp")}
          </p>
          {items === null ? (
            <p role="status" className="text-sm text-muted-foreground">
              {t("automations.loading")}
            </p>
          ) : items.length ? (
            <ul className="divide-y divide-border">
              {items.map((item) => (
                <li key={item.id} className="space-y-2 py-3">
                  <div className="flex items-baseline justify-between gap-3">
                    <h3 className="min-w-0 break-words text-sm font-medium">
                      {item.name}
                    </h3>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {t(
                        item.enabled
                          ? `automations.${item.frequency}`
                          : "automations.paused",
                      )}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {item.next_run_at
                      ? t(
                          item.enabled
                            ? "automations.next"
                            : "automations.pausedNext",
                          {
                            time: formatDateTime(
                              item.next_run_at,
                              item.timezone,
                            ),
                            timezone: item.timezone,
                          },
                        )
                      : t("automations.scheduleComplete")}
                  </p>
                  <div className="flex flex-wrap items-center gap-1">
                    <Button
                      size="xs"
                      variant="outline"
                      disabled={busy}
                      onClick={() =>
                        void act(async () => {
                          await automationsClient.run(item.id);
                          setFilter(item.id);
                          setOffset(0);
                        })
                      }
                    >
                      <Play />
                      {t("automations.runNow")}
                    </Button>
                    <Button
                      size="xs"
                      variant="ghost"
                      disabled={busy || !item.next_run_at}
                      onClick={() =>
                        void act(() =>
                          automationsClient.setEnabled(item.id, !item.enabled),
                        )
                      }
                    >
                      {t(
                        item.enabled
                          ? "automations.pause"
                          : "automations.resume",
                      )}
                    </Button>
                    <Button
                      size="xs"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => edit(item)}
                    >
                      {t("automations.edit")}
                    </Button>
                    <Button
                      size="xs"
                      variant="ghost"
                      className="text-danger"
                      disabled={busy}
                      onClick={() => void remove(item)}
                    >
                      {t("automations.delete")}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">
              {t("automations.noSchedules")}
            </p>
          )}
        </section>
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-medium">{t("automations.history")}</h2>
            <Select
              size="sm"
              className="w-auto max-w-full"
              aria-label={t("automations.history")}
              value={filter}
              onValueChange={(id) => {
                setFilter(id);
                setOffset(0);
              }}
              options={[
                { value: "", label: t("automations.allRuns") },
                ...(items ?? []).map((item) => ({
                  value: item.id,
                  label: item.name,
                })),
              ]}
            />
          </div>
          {runs.length ? (
            <ul className="divide-y divide-border">
              {runs.map((run) => (
                <RunRow key={run.id} run={run} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">
              {t("automations.noRuns")}
            </p>
          )}
          {(more || offset > 0) && (
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="xs"
                disabled={offset === 0}
                onClick={() => setOffset(offset - PAGE_SIZE)}
              >
                <ChevronLeft className="rtl:rotate-180" />
                {t("automations.previous")}
              </Button>
              <Button
                variant="outline"
                size="xs"
                disabled={!more}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                {t("automations.more")}
                <ChevronRight className="rtl:rotate-180" />
              </Button>
            </div>
          )}
        </section>
      </div>
      <Dialog
        open={editor !== null}
        onOpenChange={(open) => {
          if (!open && !busy) setEditor(null);
        }}
      >
        {editor && (
          <AutomationEditor
            key={editor === "new" ? "new" : editor.id}
            automation={editor === "new" ? undefined : editor}
            projects={projects}
            busy={busy}
            error={editError}
            onClose={() => setEditor(null)}
            onSave={(settings) =>
              void act(async () => {
                const id = editor === "new" ? undefined : editor.id;
                await automationsClient.save(settings, id);
                unsavedForms.delete(automationDraftKey(id));
              }, true)
            }
          />
        )}
      </Dialog>
    </PageContainer>
  );
}
