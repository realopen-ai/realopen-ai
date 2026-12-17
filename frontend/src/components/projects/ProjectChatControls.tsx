import { useEffect, useState } from "react";
import { FolderInput } from "lucide-react";
import { Link } from "react-router-dom";
import { projectsClient, type Project } from "@/api/projectsClient";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { useChatStore, type Conversation } from "@/store/chatStore";
import { useT } from "@/store/settingsStore";

export function ProjectChatControls({
  chat,
  disabled,
}: {
  chat: Conversation;
  disabled: boolean;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setProjects(null);
    setTarget(chat.projectId || "");
    setError(false);
    void projectsClient
      .list(controller.signal)
      .then((list) => {
        if (!controller.signal.aborted) setProjects(list);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [open, chat.projectId]);

  async function save() {
    setBusy(true);
    setError(false);
    try {
      const updated = await projectsClient.moveChat(chat.id, target || null);
      useChatStore.setState((state) => ({
        conversations: state.conversations.map((item) =>
          item.id === updated.id
            ? { ...item, projectId: updated.projectId }
            : item,
        ),
      }));
      setOpen(false);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ms-auto flex shrink-0 items-center gap-1">
      {chat.projectId && (
        <Button asChild size="xs" variant="ghost">
          <Link to={`/projects/${chat.projectId}`}>
            {t("projects.openProject")}
          </Link>
        </Button>
      )}
      <Dialog
        open={open}
        onOpenChange={(next) => {
          if (!busy) setOpen(next);
        }}
      >
        <DialogTrigger asChild>
          <Button
            size="icon-sm"
            variant="ghost"
            disabled={disabled}
            aria-label={t("projects.moveChat")}
            title={t("projects.moveChat")}
          >
            <FolderInput />
          </Button>
        </DialogTrigger>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("projects.moveChat")}</DialogTitle>
            <DialogDescription>{t("projects.moveHelp")}</DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <select
              aria-label={t("projects.title")}
              value={target}
              disabled={!projects || busy}
              onChange={(event) => setTarget(event.target.value)}
              className="mt-4 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="">{t("projects.noProject")}</option>
              {projects?.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.name}
                </option>
              ))}
            </select>
            {error && (
              <p role="alert" className="mt-2 text-sm text-destructive">
                {t("projects.error")}
              </p>
            )}
            {projects?.length === 0 && (
              <Link
                to="/projects"
                className="mt-3 inline-block text-sm underline"
              >
                {t("projects.create")}
              </Link>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => setOpen(false)}
              >
                {t("common.cancel")}
              </Button>
              <Button
                type="submit"
                disabled={
                  busy ||
                  disabled ||
                  !projects ||
                  target === (chat.projectId || "")
                }
              >
                {t("projects.save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
