import { cn } from "@/lib/utils";
import { fieldClass } from "@/components/ui/field";
import { Select } from "@/components/ui/select";
import { textDirection } from "@/lib/textDirection";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  FileText,
  FolderKanban,
  MessageSquare,
  Plus,
  Trash2,
} from "lucide-react";
import { listDocuments, type DocumentDTO } from "@/api/documentsClient";
import type { ConversationDTO } from "@/api/client";
import {
  projectsClient,
  type Project,
  type ProjectDetail,
} from "@/api/projectsClient";
import { MobileMenuButton } from "@/components/layout/Sidebar";
import { Button } from "@/components/ui/button";
import {
  cardClass,
  PageContainer,
  PageHeader,
} from "@/components/ui/primitives";
import { confirmDialog } from "@/lib/appDialogs";
import { formDraft, unsavedForms } from "@/lib/unsavedWork";
import { useKeepDraft } from "@/lib/useKeepDraft";
import { useChatStore } from "@/store/chatStore";
import { useT } from "@/store/settingsStore";

const input = cn(fieldClass, "w-full py-2");
const card = `${cardClass} space-y-4 p-4`;
const row = "flex min-w-0 items-center gap-2 rounded-lg px-3 py-2 text-sm";

const projectDraftKey = (id?: string) => `project:${id ?? "new"}`;

function ProjectSettingsForm({
  project,
  onSave,
  busy,
  footer,
}: {
  project?: Project;
  onSave: (settings: Omit<Project, "id">) => Promise<void>;
  busy: boolean;
  footer?: ReactNode;
}) {
  const t = useT();
  const key = projectDraftKey(project?.id);
  const base = JSON.stringify([project?.name, project?.instructions]);
  const [left] = useState(() =>
    formDraft<{ name: string; instructions: string }>(key, base),
  );
  const [name, setName] = useState(left?.name ?? project?.name ?? "");
  const [instructions, setInstructions] = useState(
    left?.instructions ?? project?.instructions ?? "",
  );
  const dirty =
    name.trim() !== (project?.name ?? "") ||
    instructions.trim() !== (project?.instructions ?? "");
  useKeepDraft(key, base, { name, instructions }, dirty);
  return (
    <form
      className={card}
      onSubmit={(event) => {
        event.preventDefault();
        if (name.trim() && dirty && !busy)
          void onSave({ name: name.trim(), instructions: instructions.trim() });
      }}
    >
      <h2 className="text-sm font-medium">
        {t(project ? "projects.settings" : "projects.create")}
      </h2>
      <label className="block space-y-1.5 text-sm">
        <span>{t("projects.name")}</span>
        <input
          className={input}
          value={name}
          maxLength={120}
          required
          disabled={busy}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <label className="block space-y-1.5 text-sm">
        <span>{t("projects.instructions")}</span>
        <textarea
          dir={textDirection(instructions)}
          className={`${input} resize-y`}
          value={instructions}
          maxLength={8000}
          rows={5}
          disabled={busy}
          onChange={(event) => setInstructions(event.target.value)}
        />
        <span className="block text-xs text-muted-foreground">
          {t("projects.instructionsHelp")}
        </span>
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="submit"
          size="sm"
          disabled={busy || !name.trim() || !dirty}
        >
          {t(project ? "projects.save" : "projects.create")}
        </Button>
        {footer}
      </div>
    </form>
  );
}

function ProjectWorkspace({
  id,
  onChanged,
}: {
  id: string;
  onChanged: () => void;
}) {
  const t = useT();
  const navigate = useNavigate();
  const createConversation = useChatStore((state) => state.createConversation);
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [chats, setChats] = useState<ConversationDTO[]>([]);
  const [more, setMore] = useState(false);
  const [chatOffset, setChatOffset] = useState(0);
  const [library, setLibrary] = useState<DocumentDTO[] | null>(null);
  const [documentId, setDocumentId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const refreshChats = () => {
      void projectsClient
        .chats(id, 0, controller.signal)
        .then((page) => {
          if (controller.signal.aborted) return;
          setChats(page.conversations);
          setChatOffset(page.conversations.length);
          setMore(page.more);
        })
        .catch(() => {});
    };
    window.addEventListener("realopen-automation-chats", refreshChats);
    return () => {
      controller.abort();
      window.removeEventListener("realopen-automation-chats", refreshChats);
    };
  }, [id]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      projectsClient.detail(id, controller.signal),
      projectsClient.chats(id, 0, controller.signal),
    ])
      .then(([detail, page]) => {
        if (controller.signal.aborted) return;
        setProject(detail);
        setChats(page.conversations);
        setChatOffset(page.conversations.length);
        setMore(page.more);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("projects.loadError");
      })
      .finally(() => {
        if (!controller.signal.aborted) setReady(true);
      });
    return () => controller.abort();
  }, [id]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch {
      setError("projects.error");
    } finally {
      setBusy(false);
    }
  }

  async function changeDocument(docId: string, attach: boolean) {
    await run(async () => {
      await projectsClient.changeDocument(id, docId, attach);
      setProject(await projectsClient.detail(id));
      setDocumentId("");
    });
  }

  async function remove() {
    if (
      !(await confirmDialog(t("projects.deleteConfirm"), {
        danger: true,
        confirmLabel: t("projects.delete"),
      }))
    )
      return;
    await run(async () => {
      await projectsClient.remove(id);
      unsavedForms.delete(projectDraftKey(id));
      useChatStore.setState((state) => ({
        conversations: state.conversations.map((chat) =>
          chat.projectId === id ? { ...chat, projectId: null } : chat,
        ),
      }));
      onChanged();
      navigate("/projects");
    });
  }

  if (!project) {
    return (
      <p
        role={error ? "alert" : "status"}
        className="text-sm text-muted-foreground"
      >
        {t(error || (ready ? "projects.loadError" : "projects.loading"))}
      </p>
    );
  }
  const available = library?.filter(
    (doc) => !project.documents.some((item) => item.id === doc.id),
  );
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="min-w-0 break-words text-xl font-semibold">
          {project.name}
        </h2>
        <Button
          disabled={busy}
          onClick={() =>
            void run(async () => {
              const chatId = await createConversation(false, id);
              navigate(`/${chatId}`);
            })
          }
        >
          <Plus />
          {t("projects.newChat")}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {t(error)}
        </p>
      )}
      <section className={card}>
        <h3 className="text-sm font-medium">{t("projects.chats")}</h3>
        {chats.length ? (
          <ul className="divide-y divide-border">
            {chats.map((chat) => (
              <li key={chat.id}>
                <Link className={`${row} hover:bg-accent`} to={`/${chat.id}`}>
                  <MessageSquare className="size-4 shrink-0 text-muted-foreground" />
                  <span dir="auto" className="align-interface truncate">
                    {chat.title || t("chat.newChat")}
                  </span>
                  {chat.archived && (
                    <span className="ms-auto text-xs text-muted-foreground">
                      {t("sidebar.archived")}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            {t("projects.noChats")}
          </p>
        )}
        {more && (
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                const page = await projectsClient.chats(id, chatOffset);
                setChatOffset(chatOffset + page.conversations.length);
                setChats((current) => [
                  ...current,
                  ...page.conversations.filter(
                    (chat) => !current.some((item) => item.id === chat.id),
                  ),
                ]);
                setMore(page.more);
              })
            }
          >
            {t("projects.moreChats")}
          </Button>
        )}
      </section>
      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium">{t("projects.documents")}</h3>
          {library === null && (
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  const docs = await listDocuments({ scope: "public" });
                  setLibrary(
                    docs.filter(
                      (doc) =>
                        doc.digestion_status === "ready" &&
                        doc.conversation_id === null,
                    ),
                  );
                })
              }
            >
              <Plus />
              {t("projects.addDocument")}
            </Button>
          )}
        </div>
        {project.documents.length > 0 ? (
          <ul className="divide-y divide-border">
            {project.documents.map((doc) => (
              <li className={row} key={doc.id}>
                <FileText className="size-4 shrink-0 text-muted-foreground" />
                <Link
                  className="min-w-0 flex-1 break-words hover:underline"
                  to={`/workspace/documents?document=${encodeURIComponent(doc.id)}`}
                >
                  {doc.original_filename}
                </Link>
                <Button
                  size="xs"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => void changeDocument(doc.id, false)}
                >
                  {t("projects.unlinkDocument")}
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            {t("projects.noDocuments")}
          </p>
        )}
        {available &&
          (available.length ? (
            <form
              className="flex items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                if (documentId && !busy) void changeDocument(documentId, true);
              }}
            >
              <Select
                aria-label={t("projects.chooseDocument")}
                value={documentId}
                disabled={busy}
                onValueChange={setDocumentId}
                options={[
                  { value: "", label: t("projects.chooseDocument") },
                  ...available.map((doc) => ({
                    value: doc.id,
                    label: doc.original_filename,
                  })),
                ]}
              />
              <Button size="sm" type="submit" disabled={busy || !documentId}>
                {t("projects.linkDocument")}
              </Button>
            </form>
          ) : (
            <p className="text-sm text-muted-foreground">
              {t("projects.noAvailableDocuments")}{" "}
              <Link to="/workspace/documents" className="underline">
                {t("projects.openDocuments")}
              </Link>
            </p>
          ))}
      </section>
      <ProjectSettingsForm
        project={project}
        busy={busy}
        onSave={(settings) =>
          run(async () => {
            const saved = await projectsClient.update(id, settings);
            setProject({ ...project, ...saved });
            onChanged();
          })
        }
        footer={
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => void remove()}
            className="text-danger"
          >
            <Trash2 />
            {t("projects.delete")}
          </Button>
        }
      />
    </div>
  );
}

export function ProjectsPage() {
  const t = useT();
  const { projectId } = useParams();
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const refresh = () => setRevision((value) => value + 1);

  useEffect(() => {
    const controller = new AbortController();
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
  }, [revision]);

  async function create(settings: Omit<Project, "id">) {
    setBusy(true);
    setError(false);
    try {
      const project = await projectsClient.create(settings);
      unsavedForms.delete(projectDraftKey());
      refresh();
      navigate(`/projects/${project.id}`);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageContainer className="space-y-5">
      <PageHeader
        title={t("projects.title")}
        description={t("projects.description")}
        leading={<MobileMenuButton />}
      />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {t("projects.error")}
        </p>
      )}
      <div className="grid items-start gap-4 md:grid-cols-[14rem_minmax(0,1fr)]">
        <nav aria-label={t("projects.title")} className="space-y-1">
          <Button
            size="sm"
            asChild
            variant={projectId ? "ghost" : "secondary"}
            className="w-full justify-start"
          >
            <Link to="/projects">
              <Plus />
              {t("projects.create")}
            </Link>
          </Button>
          {projects?.map((project) => (
            <Link
              key={project.id}
              to={`/projects/${project.id}`}
              aria-current={project.id === projectId ? "page" : undefined}
              className={`${row} hover:bg-accent aria-[current=page]:bg-accent`}
            >
              <FolderKanban className="size-4 shrink-0 text-muted-foreground" />
              <span dir="auto" className="align-interface truncate">
                {project.name}
              </span>
            </Link>
          ))}
        </nav>
        {projectId ? (
          <ProjectWorkspace
            key={projectId}
            id={projectId}
            onChanged={refresh}
          />
        ) : (
          <ProjectSettingsForm busy={busy} onSave={create} />
        )}
      </div>
    </PageContainer>
  );
}
