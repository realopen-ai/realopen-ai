import { copyText } from "@/lib/insecurePage";
import { fieldClass } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { toolActivity } from "@/lib/toolActivity";
import { Select } from "@/components/ui/select";
import { filesNeverArrived, retryPlan } from "@/lib/chatRegeneration";
import { errorText } from "@/lib/errorText";
import { digestText, progressByFile } from "@/lib/digestProgress";
import { textDirection } from "@/lib/textDirection";
import { VideoPlayer } from "@/components/ui/VideoPlayer";
import { chatVideoResult } from "@/lib/chatVideoResult";
import { useImageViewerStore } from "@/store/imageViewerStore";
import type { PinnedArtifact } from "@/api/artifactsClient";
import { memo, useState, useRef, useCallback, useEffect } from "react";
import {
  CircleStop,
  Brain,
  ChevronDown,
  ChevronLeft,
  Pencil,
  Send,
  ChevronRight,
  Eye,
  Copy,
  Volume2,
  RefreshCw,
  Check,
  Loader2,
  Image,
  FileCode,
  FileText,
  Quote,
  AlertCircle,
  Download,
  FileType,
  Mic,
  XCircle,
  Pause,
  Play,
  Square,
  RotateCcw,
  RotateCw,
  Circle,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { markdownCodeComponents } from "@/components/chat/MarkdownCodeBlock";
import { isChatStreaming } from "@/lib/conversationActivity";
import { usePacedText } from "@/lib/redrawPace";
import { elapsedMilliseconds } from "@/lib/timing";
import { toolAccessDetails } from "@/lib/toolAccessDetails";
import { toolOutputDetails } from "@/lib/toolOutputDetails";
import { WebFetchDetail } from "@/components/chat/WebFetchDetail";
import { SearchSourceCards } from "@/components/chat/SearchSourceCards";
import { SelectedCommandSources } from "@/components/chat/SelectedCommandSources";
import { parseSlashCommand } from "@/components/chat/InputArea";
import { HighlightedCode } from "@/components/ui/HighlightedCode";
import type { Message, ToolCallResult, MessageBlock } from "@/store/chatStore";
import { formatWorkspaceTreeOutput } from "@/lib/workspaceTreeOutput";
import { useChatStore } from "@/store/chatStore";
import type { RetrievedSourceDTO } from "@/api/documentsClient";
import { useLibreOffice } from "@/lib/useLibreOffice";
import { t, useT } from "@/store/settingsStore";
import {
  FileViewerModal,
  type ViewerFormat,
} from "@/components/chat/FileViewerModal";
import type { ToolApproval } from "@/api/approvalsClient";
import {
  ApprovalDetails,
  ToolApprovalCard,
} from "@/components/chat/ToolApprovalCard";
import { cn } from "@/lib/utils";
import { formatCodeExecOutput } from "@/lib/codeExecOutput";
import {
  FACT_TEXTS,
  VALUE_TEXTS,
  presentCoderToolOutput,
  type CoderCheck,
} from "@/lib/coderToolPresentation";
import { useUIStore } from "@/store/uiStore";
import { useSandboxStore } from "@/store/sandboxStore";
import { ReadAloudPlayer, type ReadingState } from "@/voice/readAloud";
import { DeckArtifact } from "@/components/learn/DeckArtifact";
import { QuizArtifact } from "@/components/learn/QuizArtifact";
import { NoteArtifact } from "@/components/learn/NoteArtifact";
import { SourceAction } from "@/components/learn/SourceAction";
import { artifactCitationLocations } from "@/lib/sourceNavigation";
import { LensSearchDetail } from "@/components/chat/LensSearchDetail";
import { MessageImages } from "@/components/chat/MessageImages";
import { Link, useLocation } from "react-router-dom";
import { sideTabRouteKey, type FilePreview } from "@/lib/rightPanelTabs";

// ─── Source Cards (RAG citations — rendered inside a tool_call block) ──

function SourceImage({ chunkId }: { chunkId: string }) {
  const translate = useT();
  // Lazy-load the image only when the card is expanded. We use a simple
  // <img> tag — the browser handles caching via the Cache-Control header
  // the backend sets.
  const [loaded, setLoaded] = useState(false);
  const [errored, setErrored] = useState(false);
  if (errored) return null;
  return (
    <div className="mt-1.5 rounded-md overflow-hidden border border-border/40 bg-background/40 max-w-70">
      {!loaded && (
        <div className="w-full h-30 flex items-center justify-center text-[11px] text-muted-foreground">
          {translate("tool.detail.loadingImage")}
        </div>
      )}
      <img
        src={`/api/documents/chunks/${chunkId}/image`}
        alt={translate("tool.detail.documentImage")}
        className={cn("w-full h-auto", loaded ? "block" : "hidden")}
        onLoad={() => setLoaded(true)}
        onError={() => setErrored(true)}
        loading="lazy"
      />
    </div>
  );
}

function highlightExactText(text: string, query?: string) {
  if (!query) return text;
  const literal = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return text.split(new RegExp(`(${literal})`, "giu")).map((part, index) =>
    index % 2 === 0 ? (
      part
    ) : (
      <mark key={index} className="rounded-sm bg-warning/40 text-foreground">
        {part}
      </mark>
    ),
  );
}

function SourceCards({
  sources,
  conversationId,
  exactText,
}: {
  sources: RetrievedSourceDTO[];
  conversationId: string;
  exactText?: string;
}) {
  const translate = useT();
  const temporary = useChatStore((store) =>
    store.conversations.some(
      (chat) => chat.id === conversationId && chat.temporary,
    ),
  );
  const [expanded, setExpanded] = useState(true);
  const [openIdx, setOpenIdx] = useState<number | null>(0);

  if (!sources.length) return null;

  return (
    <div className="mt-1">
      <button
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center gap-1.5 py-1 text-start text-muted-foreground hover:text-foreground transition-colors rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
      >
        {expanded ? (
          <ChevronDown className="w-3 h-3 shrink-0" />
        ) : (
          <ChevronRight className="rtl:rotate-180 w-3 h-3 shrink-0" />
        )}
        <Quote className="w-3 h-3 shrink-0" />
        <span className="text-[12px] font-medium">
          {translate(
            sources.length === 1 ? "tool.detail.source" : "tool.detail.sources",
            { count: sources.length },
          )}
        </span>
        <span className="text-[11px] text-muted-foreground truncate">
          {translate("tool.detail.retrievedDocuments")}
        </span>
      </button>

      {/* Source rows */}
      {expanded && (
        <div className="mt-1 ms-4.5 divide-y divide-border/50 overflow-hidden rounded-lg border border-border/70 bg-card">
          {sources.map((s, i) => {
            const isOpen = openIdx === i;
            const locationParts: string[] = [];
            if (s.page_number != null)
              locationParts.push(`p. ${s.page_number}`);
            if (s.artifact && s.section_title)
              locationParts.push(s.section_title);
            if (s.line_start != null && s.line_end != null) {
              if (s.line_start === s.line_end) {
                locationParts.push(`L${s.line_start}`);
              } else {
                locationParts.push(`L${s.line_start}–${s.line_end}`);
              }
            }
            const location =
              locationParts.length > 0 ? locationParts.join(", ") : "";
            const isImage = s.chunk_type === "image_description" && s.has_image;
            return (
              <div key={s.chunk_id}>
                {/* Row header */}
                <button
                  onClick={() => setOpenIdx(isOpen ? null : i)}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 text-start hover:bg-surface-hover/60 transition-colors"
                >
                  {isOpen ? (
                    <ChevronDown className="w-3 h-3 text-muted-foreground shrink-0" />
                  ) : (
                    <ChevronRight className="rtl:rotate-180 w-3 h-3 text-muted-foreground shrink-0" />
                  )}
                  <FileText className="w-3 h-3 text-muted-foreground shrink-0" />
                  <span
                    dir="auto"
                    className="align-interface text-[11.5px] font-medium text-foreground truncate flex-1"
                    title={s.document_filename}
                  >
                    {s.document_filename}
                  </span>
                  {isImage && (
                    <Image className="w-3 h-3 text-muted-foreground shrink-0" />
                  )}
                  {location && (
                    <span
                      dir="auto"
                      className="align-interface max-w-[40%] shrink-0 truncate text-[11px] text-muted-foreground"
                      title={location}
                    >
                      {location}
                    </span>
                  )}
                  <span className="text-[11px] text-muted-foreground shrink-0 tabular-nums">
                    {(s.score * 100).toFixed(0)}%
                  </span>
                </button>
                {/* Row body (snippet / full text + optional image) */}
                {isOpen && (
                  <div className="px-2.5 pb-2 pt-0.5">
                    <p className="text-[11.5px] leading-relaxed text-muted-foreground whitespace-pre-wrap">
                      {highlightExactText(s.text, exactText)}
                    </p>
                    {isImage && <SourceImage chunkId={s.chunk_id} />}
                    {!temporary && (
                      <SourceAction
                        documentId={s.artifact ? undefined : s.document_id}
                        artifact={s.artifact}
                        page={s.page_number}
                        chunk={s.chunk_id}
                        excerpt={s.text}
                        title={s.document_filename}
                      />
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ─── Digest Progress (RAG ingestion, shown inline on user message) ──

/**
 * Inline digestion progress indicator shown on the user's message
 * bubble when they uploaded documents via chat. The backend streams
 * `document_digest_*` SSE events while it extracts text, chunks,
 * describes images, and embeds — we render a compact progress bar
 * per file so the user sees real-time feedback in the conversation
 * itself, not just in the right-panel terminal.
 *
 * Visibility rules:
 *   - Only shown when message.digestProgress is non-empty.
 *   - Auto-hides a file's indicator 5 seconds after it reaches
 *     "done" or "error" so the conversation doesn't accumulate
 *     stale progress bars.
 */
function DigestProgressIndicator({
  items,
}: {
  items: NonNullable<Message["digestProgress"]>;
}) {
  if (!items.length) return null;

  return (
    <div className="flex flex-col gap-1.5 mb-1.5 justify-end">
      {progressByFile(items).map((p, index) => {
        const { filename } = p;
        const isDone = p.stage === "done";
        const isError = p.stage === "error";
        const isRunning = !isDone && !isError;
        return (
          <div
            key={`${filename}-${index}`}
            className={cn(
              "rounded-lg px-2.5 py-1.5 text-[11px]",
              isError
                ? "bg-danger/10 text-danger"
                : isDone
                  ? "bg-success/10 text-success"
                  : "bg-warning/10 text-warning",
            )}
          >
            <div className="flex items-center gap-1.5">
              {isRunning ? (
                <Loader2 className="w-3 h-3 animate-spin shrink-0" />
              ) : isDone ? (
                <Check className="w-3 h-3 shrink-0" />
              ) : (
                <AlertCircle className="w-3 h-3 shrink-0" />
              )}
              <span
                dir="auto"
                className="align-interface font-medium truncate flex-1"
                title={filename}
              >
                {filename}
              </span>
              <span className="opacity-80 shrink-0 tabular-nums">
                {p.percent}%
              </span>
            </div>
            {/* Progress bar */}
            <div className="mt-1 h-1 rounded-full bg-foreground/10 overflow-hidden">
              <div
                className={cn(
                  "h-full transition-all duration-300",
                  isError ? "bg-danger" : isDone ? "bg-success" : "bg-warning",
                )}
                style={{ width: `${p.percent}%` }}
              />
            </div>
            {/* Stage label */}
            <div
              className={cn(
                "mt-0.5 text-[11px] opacity-70",
                !isError && "truncate",
              )}
            >
              {digestText({ ...p, details: p.error || p.details })}
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ─── Thinking Block (per-segment, collapsible) ──────────────────────

function ThinkingBlockView({ block }: { block: MessageBlock }) {
  const translate = useT();
  const [expanded, setExpanded] = useState<boolean>(false);
  const isThinking = block.duration == null;
  const roundedDuration = Math.max(0, Math.round(block.duration ?? 0));

  // Quiet disclosure — muted icon + muted label + chevron. Never competes
  // with the response below it; expanded content stays clearly secondary.
  return (
    <div className="my-1">
      <button
        onClick={() => setExpanded(!expanded)}
        className="-mx-2 flex w-[calc(100%+1rem)] cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-start text-[12.5px] text-muted-foreground transition-colors hover:bg-secondary/70 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
        aria-expanded={expanded}
      >
        {isThinking ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin" />
        ) : (
          <Brain className="size-3.5 shrink-0" />
        )}
        <span>
          {block.agent === "coder" && `${translate("message.coder")} · `}
          {isThinking
            ? translate("message.thinking")
            : translate("message.thoughtFor", { seconds: roundedDuration })}
        </span>
        {expanded ? (
          <ChevronDown className="w-3 h-3 shrink-0" />
        ) : (
          <ChevronRight className="rtl:rotate-180 w-3 h-3 shrink-0" />
        )}
      </button>
      {expanded && (
        <div className="mb-2 ms-[6px] mt-1 border-s border-border ps-[15px] animate-fade-in">
          <p
            dir={textDirection(block.content)}
            className="text-[13px] text-muted-foreground leading-relaxed whitespace-pre-wrap"
          >
            {block.content ||
              (isThinking ? translate("message.thinkingDescription") : "")}
          </p>
        </div>
      )}
    </div>
  );
}

// ─── Markdown ────────────────────────────────────────────────────────

const REMARK_PLUGINS = [remarkGfm];

/** Reading Markdown is slow for long texts: only do it when the text changes. */
const MarkdownText = memo(function MarkdownText({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={REMARK_PLUGINS}
      components={markdownCodeComponents}
    >
      {text}
    </ReactMarkdown>
  );
});

// ─── Text Block ──────────────────────────────────────────────────────

function TextBlockView({
  block,
  isStreaming,
}: {
  block: MessageBlock;
  isStreaming: boolean;
}) {
  const text = usePacedText(block.content ?? "", isStreaming);
  return (
    <div
      dir={textDirection(block.content)}
      className={cn(
        "prose prose-sm dark:prose-invert max-w-none leading-relaxed",
        isStreaming && "streaming-cursor",
      )}
      style={{ fontSize: "var(--app-font-size)" }}
    >
      <MarkdownText text={text || (isStreaming ? "" : "...")} />
    </div>
  );
}

// ─── Error Block ─────────────────────────────────────────────────────

function ErrorBlockView({ block }: { block: MessageBlock }) {
  return (
    <div className="rounded-lg border border-danger/25 bg-danger/5 px-3 py-2 my-2">
      <div className="flex items-start gap-2">
        <AlertCircle className="w-4 h-4 text-danger shrink-0 mt-0.5" />
        <p className="text-[12.5px] text-danger leading-relaxed">
          {errorText(block.content)}
        </p>
      </div>
    </div>
  );
}

// ─── Tool Call Block (compact activity row, expandable) ───────────

function StatusDot({ status }: { status: string }) {
  if (status === "running")
    return <span className="w-1.5 h-1.5 rounded-full bg-warning pulse-dot" />;
  if (status === "completed")
    return <span className="w-1.5 h-1.5 rounded-full bg-success" />;
  if (status === "error")
    return <span className="w-1.5 h-1.5 rounded-full bg-danger" />;
  return null;
}

function refusalLabel(status: ToolApproval["status"]): string {
  return status === "expired" || status === "unavailable"
    ? `approval.${status}`
    : "approval.denied";
}

function ToolCallBlockView({
  block,
  isStreaming,
  interrupted,
  conversationId,
  canViewPptx,
  onViewPptx,
}: {
  block: MessageBlock;
  conversationId: string;
  isStreaming: boolean;
  /** The response was stopped, so a call left running is over too. */
  interrupted: boolean;
  canViewPptx: boolean;
  onViewPptx: (
    reportId: string,
    filename: string,
    downloadUrl: string,
    format: ViewerFormat,
    artifactVersion?: PinnedArtifact,
  ) => void;
}) {
  const translate = useT();
  const [expanded, setExpanded] = useState<boolean | null>(null);
  if (!block.toolCall) return null;
  const cutOff = interrupted && block.toolCall.status === "running";
  const tc: ToolCallResult = cutOff
    ? { ...block.toolCall, status: "warning" }
    : block.toolCall;
  if (
    tc.approval?.status === "waiting" &&
    tc.status === "running" &&
    isStreaming
  )
    return <ToolApprovalCard key={tc.approval.id} approval={tc.approval} />;
  const stagedOutputs = tc.genResults?.filter(
    (result) => result.type === "temporary_output",
  );
  if (stagedOutputs?.length && tc.status === "completed") {
    return (
      <div className="rounded-xl border bg-card px-4 py-3">
        {stagedOutputs.map((result, index) => (
          <p key={index} className="text-sm font-medium">
            {result.title}
          </p>
        ))}
        <p className="mt-1 text-xs text-muted-foreground">
          {translate("temporaryChat.stagedOutput")}
        </p>
      </div>
    );
  }
  const quizzes = tc.genResults?.filter((r) => r.type === "quiz" && r.quiz_id);
  if (quizzes?.length && tc.status === "completed")
    return (
      <>
        {quizzes.map((q) => (
          <QuizArtifact
            key={q.quiz_id}
            id={q.quiz_id!}
            title={q.title ?? translate("learn.quizzes")}
            count={q.question_count ?? 0}
          />
        ))}
      </>
    );
  const noteArtifacts = tc.genResults?.filter(
    (r) => r.type === "study_note" && r.note_id,
  );
  if (noteArtifacts?.length && tc.status === "completed")
    return (
      <>
        {noteArtifacts.map((note) => (
          <NoteArtifact
            key={note.note_id}
            id={note.note_id!}
            title={note.title ?? translate("learn.notes")}
          />
        ))}
      </>
    );
  const deckArtifacts = tc.genResults?.filter(
    (r) => r.type === "flashcard_deck" && r.deck_id,
  );
  if (deckArtifacts?.length && tc.status === "completed")
    return (
      <>
        {deckArtifacts.map((deck) => (
          <DeckArtifact
            key={deck.deck_id}
            id={deck.deck_id!}
            title={deck.title ?? translate("learn.flashcards")}
            count={deck.card_count ?? 0}
          />
        ))}
      </>
    );

  // Detect deliverable-producing tool calls (report_gen / pptx_gen /
  // excel_gen all use ToolType.IMAGE_GEN but carry genResults with type
  // "report", "presentation" or "excel"). We override the label
  // for these. Also detect during the "running" phase via the tool call
  // title.
  const hasDeliverable = tc.genResults?.some(
    (r) =>
      r.type === "report" || r.type === "presentation" || r.type === "excel",
  );
  const isPresentationDeliverable = tc.genResults?.some(
    (r) => r.type === "presentation",
  );
  const isExcelDeliverable = tc.genResults?.some((r) => r.type === "excel");
  // During "running" phase, genResults aren't set yet — detect via title.
  // The running event title is "Calling use_report_gen",
  // "Calling use_pptx_gen" or "Calling use_excel_gen".
  const titleLower = (tc.title || "").toLowerCase();
  const isReportTool =
    hasDeliverable ||
    (tc.status === "running" && titleLower.includes("report"));
  const isPresentationTool =
    isPresentationDeliverable ||
    (tc.status === "running" && titleLower.includes("pptx"));
  const isExcelTool =
    isExcelDeliverable ||
    (tc.status === "running" && titleLower.includes("excel"));

  // Human-readable action labels per tool type — the collapsed activity
  // row shows ONLY this (plus status icon / duration / short target),
  // keeping the conversation quiet. Progressive disclosure: full detail
  // appears only when the row is expanded.
  const configs: Record<string, { label: string; runningLabel: string }> = {
    quizzes: {
      label: translate("quiz.created"),
      runningLabel: translate("quiz.creating"),
    },
    notes: {
      label: translate("learn.noteCreated"),
      runningLabel: translate("learn.noteCreating"),
    },
    artifact: {
      label: translate("artifacts.tool"),
      runningLabel: translate("artifacts.toolRunning"),
    },
    flashcards: {
      label: translate("learn.created"),
      runningLabel: translate("learn.creating"),
    },
    websearch: {
      label: translate("tool.websearch.done"),
      runningLabel: translate("tool.websearch.running"),
    },
    webfetch: {
      label: translate("tool.webfetch.done"),
      runningLabel: translate("tool.webfetch.running"),
    },
    image_search: {
      label: translate(
        tc.imageScope === "library"
          ? "tool.lens.libraryDone"
          : tc.imageScope === "chat"
            ? "tool.lens.chatDone"
            : "tool.lens.done",
      ),
      runningLabel: translate(
        tc.imageScope === "library"
          ? "tool.lens.libraryRunning"
          : tc.imageScope === "chat"
            ? "tool.lens.chatRunning"
            : "tool.lens.running",
      ),
    },
    vision: {
      label: translate("tool.vision.done"),
      runningLabel: translate("tool.vision.running"),
    },
    deepsearch: {
      label: translate("tool.deepsearch.done"),
      runningLabel: translate("tool.deepsearch.running"),
    },
    code_exec: {
      label: translate("tool.code.done"),
      runningLabel: translate("tool.code.running"),
    },
    tables: {
      label: translate("tool.tables.done"),
      runningLabel: translate("tool.tables.running"),
    },
    fields: {
      label: translate("tool.fields.done"),
      runningLabel: translate("tool.fields.running"),
    },
    skill: {
      label: translate("tool.skill.done"),
      runningLabel: translate("tool.skill.running"),
    },
    tool_access: {
      label: translate("tool.access.done"),
      runningLabel: translate("tool.access.running"),
    },
    tool_output: {
      label: translate("tool.output.done"),
      runningLabel: translate("tool.output.running"),
    },
    file_read: {
      label: translate("tool.fileRead.done"),
      runningLabel: translate("tool.fileRead.running"),
    },
    file_write: {
      label: translate("tool.fileWrite.done"),
      runningLabel: translate("tool.fileWrite.running"),
    },
    video_gen: {
      label: translate("tool.video.done"),
      runningLabel: translate("tool.video.running"),
    },
    image_gen: {
      label: translate("tool.image.done"),
      runningLabel: translate("tool.image.running"),
    },
    sandbox: {
      label: translate("tool.workspace.done"),
      runningLabel: translate("tool.workspace.running"),
    },
    preview: {
      label: translate("tool.preview.done"),
      runningLabel: translate("tool.preview.running"),
    },
    report_gen: {
      label: translate("tool.report.done"),
      runningLabel: translate("tool.report.running"),
    },
    presentation_gen: {
      label: translate("tool.presentation.done"),
      runningLabel: translate("tool.presentation.running"),
    },
    excel_gen: {
      label: translate("tool.spreadsheet.done"),
      runningLabel: translate("tool.spreadsheet.running"),
    },
  };

  // For image_gen type with deliverable genResults or report/pptx/excel
  // title during running, override to show document label instead
  // of image label.
  let effectiveType: string = tc.type;

  if (
    tc.type === "image_gen" &&
    (isReportTool || isPresentationTool || isExcelTool)
  ) {
    effectiveType = isPresentationTool
      ? "presentation_gen"
      : isExcelTool
        ? "excel_gen"
        : "report_gen";
  }

  const activity = toolActivity(tc);
  const { label, runningLabel } = tc.approval
    ? { label: tc.approval.action, runningLabel: tc.approval.action }
    : activity
      ? {
          label: translate(`tool.activity.${activity}.done`),
          runningLabel: translate(`tool.activity.${activity}.running`),
        }
      : (configs[effectiveType] ?? { label: tc.title, runningLabel: tc.title });

  // Display label: "Generating..." while running, "Generated ..." when done
  const access =
    tc.type === "tool_access" ||
    (tc.type === "artifact" && tc.status === "warning")
      ? toolAccessDetails(tc.output)
      : null;
  const outputPage =
    tc.type === "tool_output" ? toolOutputDetails(tc.output) : null;
  const displayLabel = cutOff
    ? `${label} · ${translate("coderTask.status.interrupted")}`
    : tc.status === "warning"
      ? translate(
          tc.approval
            ? refusalLabel(tc.approval.status)
            : access?.readRequired
              ? "tool.access.readRequired"
              : "tool.access.deferred",
        )
      : tc.status === "error"
        ? translate("chat.toolFailed")
        : tc.status === "running"
          ? runningLabel
          : access && !access.loaded.length && access.alreadyLoaded.length
            ? translate("tool.access.alreadyDone")
            : label;

  // Short target shown inline after the label (file path for file tools,
  // query for searches) — keeps the row scannable.
  const shortTarget = tc.approval
    ? tc.status === "warning" && !cutOff
      ? `${tc.approval.action} · ${tc.approval.service}`
      : tc.approval.service
    : access?.requested.length
      ? access.requested.join(", ")
      : outputPage
        ? outputPage.sourceTitle ||
          outputPage.sourceTool ||
          outputPage.resultRef
        : tc.type === "skill" && tc.skillName
          ? `${tc.skillName} · ${tc.skillResource || "SKILL.md"}`
          : tc.filePath && tc.filePath !== "/workspace"
            ? tc.filePath
            : tc.type === "websearch" ||
                tc.type === "webfetch" ||
                tc.type === "image_search" ||
                tc.type === "deepsearch"
              ? tc.query
              : undefined;

  const resultCount =
    tc.imageResults?.length || tc.webResults?.length || tc.genResults?.length;
  const elapsed =
    Number.isFinite(tc.durationMs) && (tc.durationMs ?? -1) >= 0
      ? tc.durationMs!
      : elapsedMilliseconds(tc.startedAt, tc.completedAt);
  const duration = elapsed == null ? null : (elapsed / 1000).toFixed(1);

  // Auto-expand while running so the user sees progress, AND auto-expand
  // when completed with deliverables so the download badge is visible.
  const autoExpand =
    tc.type !== "tool_access" &&
    tc.type !== "tool_output" &&
    (tc.status === "error" ||
      (tc.type === "image_search" && tc.status === "completed") ||
      tc.status === "running" ||
      ((tc.type === "file_read" || tc.type === "file_write") &&
        tc.status === "completed") ||
      ((isReportTool ||
        isPresentationTool ||
        isExcelTool ||
        tc.type === "video_gen") &&
        tc.status === "completed"));
  const isExpanded = expanded ?? autoExpand;

  return (
    <div className="my-1">
      {/* Activity row — click to toggle details */}
      <button
        onClick={() => setExpanded(!isExpanded)}
        className="group -mx-2 flex w-[calc(100%+1rem)] items-center gap-2 rounded-lg px-2 py-1.5 text-start transition-colors hover:bg-secondary/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
        aria-expanded={isExpanded}
      >
        {/* Status icon — colored only for terminal states */}
        {tc.status === "running" ? (
          <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0 text-muted-foreground" />
        ) : tc.status === "error" ? (
          <XCircle className="w-3.5 h-3.5 shrink-0 text-danger" />
        ) : cutOff ? (
          <CircleStop className="w-3.5 h-3.5 shrink-0 text-muted-foreground" />
        ) : tc.status === "warning" ? (
          <AlertCircle className="w-3.5 h-3.5 shrink-0 text-warning" />
        ) : (
          <Check className="w-3.5 h-3.5 shrink-0 text-success" />
        )}
        <span
          dir="auto"
          className={cn(
            "align-interface text-[12.5px] transition-colors truncate",
            tc.status === "warning" && !cutOff
              ? "text-warning"
              : "text-muted-foreground group-hover:text-foreground",
          )}
        >
          {displayLabel}
        </span>
        {shortTarget && (
          <span
            dir="auto"
            className="align-interface text-[11.5px] text-muted-foreground truncate"
          >
            {shortTarget}
          </span>
        )}
        {resultCount ? (
          <span className="text-[11px] text-muted-foreground shrink-0">
            · {resultCount}
          </span>
        ) : null}
        <span className="flex-1" />
        {duration ? (
          <span className="text-[11px] text-muted-foreground tabular-nums shrink-0">
            {duration}s
          </span>
        ) : null}
        {isExpanded ? (
          <ChevronDown className="w-3 h-3 text-muted-foreground shrink-0" />
        ) : (
          <ChevronRight className="rtl:rotate-180 w-3 h-3 text-muted-foreground shrink-0" />
        )}
      </button>

      {/* Expandable detail — subtle secondary surface, max height + scroll
          for big outputs. Details only when expanded. */}
      {isExpanded && (
        <div
          className={cn(
            "mb-2 ms-5.5 mt-1",
            // Files and code scroll inside their own frame.
            ![
              "video_gen",
              "image_gen",
              "file_write",
              "code_exec",
              "tables",
              "fields",
            ].includes(tc.type) &&
              !(tc.type === "file_read" && tc.fileContent) &&
              "max-h-96 overflow-y-auto",
          )}
        >
          {tc.approval && (
            <div className="mb-2">
              <ApprovalDetails
                details={tc.approval.details}
                label={translate("approval.request")}
              />
            </div>
          )}
          <ToolCallDetail
            tc={tc}
            canViewPptx={canViewPptx}
            onViewPptx={onViewPptx}
          />
          {/* Live task-progress lines (deep research steps) */}
          {tc.steps && tc.steps.length > 0 && (
            <ul className="mt-2 space-y-1">
              {tc.steps.map((s, i) => (
                <li
                  key={i}
                  className="flex items-center gap-2 text-[12px] text-muted-foreground"
                >
                  {s.status === "done" ? (
                    <Check className="w-3 h-3 text-success shrink-0" />
                  ) : s.status === "running" ? (
                    <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                  ) : (
                    <span
                      className="w-3 h-3 flex items-center justify-center shrink-0"
                      aria-hidden="true"
                    >
                      <span className="w-1 h-1 rounded-full bg-muted-foreground/40" />
                    </span>
                  )}
                  <span dir="auto" className="align-interface truncate">
                    {s.label}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {/* RAG sources inside the tool call block */}
          {tc.sources && tc.sources.length > 0 && (
            <SourceCards
              sources={tc.sources}
              conversationId={conversationId}
              exactText={
                tc.toolName === "find_attachment_text" ||
                tc.title === "Finding exact text"
                  ? tc.query
                  : undefined
              }
            />
          )}
        </div>
      )}
    </div>
  );
}

/** Title bar of a framed result. */
const toolFrameHeader =
  "flex min-h-8 items-center justify-between gap-3 border-b border-border/50 bg-card px-3 py-1 text-[11.5px] text-muted-foreground";

function ToolCallDetail({
  tc,
  canViewPptx,
  onViewPptx,
}: {
  tc: ToolCallResult;
  canViewPptx: boolean;
  onViewPptx: (
    reportId: string,
    filename: string,
    downloadUrl: string,
    format: ViewerFormat,
    artifactVersion?: PinnedArtifact,
  ) => void;
}) {
  if (tc.type === "vision") return <VisionDetail tc={tc} />;
  const coderPresentation =
    tc.agent === "coder" || Boolean(tc.toolName) || tc.type === "sandbox"
      ? presentCoderToolOutput(tc.output, {
          toolName: tc.toolName,
          title: tc.title,
          exitCode: tc.exitCode,
        })
      : null;
  if (tc.status === "error") {
    if (
      (tc.type === "code_exec" && coderPresentation) ||
      (tc.type === "tables" && tc.code)
    )
      return <CodeExecDetail tc={tc} />;
    if (coderPresentation)
      return <CoderToolResultDetail result={coderPresentation} />;
    return (
      <p role="alert" className="whitespace-pre-wrap text-[11.5px] text-danger">
        {tc.error || tc.output || tc.title}
      </p>
    );
  }
  if (
    tc.type === "tool_access" ||
    (tc.type === "artifact" &&
      tc.status === "warning" &&
      toolAccessDetails(tc.output).readRequired)
  )
    return <ToolAccessDetail tc={tc} />;
  if (tc.type === "tool_output") return <ToolOutputDetail tc={tc} />;
  if (tc.type === "skill") return <SkillToolDetail tc={tc} />;
  if (tc.type === "websearch") return <WebSearchDetail tc={tc} />;
  if (tc.type === "webfetch") return <WebFetchDetail tc={tc} />;
  if (tc.type === "image_search") return <LensSearchDetail call={tc} />;
  if (tc.type === "fields" && tc.status === "running")
    return (
      <p className="text-[11.5px] text-muted-foreground">
        {tc.title}
        {tc.progress &&
          tc.progress.total > 0 &&
          ` · ${tc.progress.completed}/${tc.progress.total}`}
      </p>
    );
  if (["code_exec", "tables", "fields"].includes(tc.type))
    return <CodeExecDetail tc={tc} />;
  if (tc.type === "file_read" || tc.type === "file_write")
    return <FileToolDetail tc={tc} />;
  if (tc.type === "preview") return <PreviewToolDetail tc={tc} />;
  if (coderPresentation)
    return <CoderToolResultDetail result={coderPresentation} />;
  if (tc.type === "video_gen") return <VideoGenDetail tc={tc} />;
  if (tc.type === "image_gen") {
    // Check genResults for report/presentation/excel deliverables
    const hasDeliverable = tc.genResults?.some(
      (r) =>
        r.type === "report" || r.type === "presentation" || r.type === "excel",
    );
    // During "running" phase, genResults aren't set yet — detect via title
    const titleLower = (tc.title || "").toLowerCase();
    const isReportOrPptx =
      hasDeliverable ||
      (tc.status === "running" &&
        (titleLower.includes("report") ||
          titleLower.includes("pptx") ||
          titleLower.includes("excel")));
    if (isReportOrPptx) {
      return (
        <ReportGenDetail
          tc={tc}
          canViewPptx={canViewPptx}
          onViewPptx={onViewPptx}
        />
      );
    }
    return <ImageGenDetail tc={tc} />;
  }
  return <GenericToolDetail tc={tc} />;
}

function SkillToolDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const resource = tc.skillResource || "SKILL.md";
  return (
    <div className="space-y-2 text-[12.5px]">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        <dt className="text-muted-foreground">
          {translate("tool.skill.name")}
        </dt>
        <dd dir="ltr" className="min-w-0 break-words font-mono text-left">
          {tc.skillName || tc.title}
        </dd>
        <dt className="text-muted-foreground">
          {translate("tool.skill.resource")}
        </dt>
        <dd dir="ltr" className="min-w-0 break-all font-mono text-left">
          {resource}
        </dd>
      </dl>
      <p className="text-muted-foreground">
        {translate(
          resource === "SKILL.md"
            ? "tool.skill.instructionsInfo"
            : "tool.skill.referenceInfo",
        )}
      </p>
    </div>
  );
}

function ToolOutputDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const page = toolOutputDetails(tc.output);
  if (!page)
    return (
      <p
        dir={tc.output ? "ltr" : undefined}
        className="whitespace-pre-wrap break-words text-[12.5px] text-muted-foreground"
      >
        {tc.output ||
          translate(
            tc.status === "running"
              ? "tool.output.loadingInfo"
              : "tool.output.unavailable",
          )}
      </p>
    );
  return (
    <div className="space-y-3 text-[12.5px]">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        {(page.sourceTitle || page.sourceTool) && (
          <>
            <dt className="text-muted-foreground">
              {translate("tool.output.source")}
            </dt>
            <dd className="min-w-0 break-words">
              {page.sourceTitle || page.sourceTool}
            </dd>
          </>
        )}
        <dt className="text-muted-foreground">
          {translate("tool.output.reference")}
        </dt>
        <dd dir="ltr" className="min-w-0 break-all font-mono text-left">
          {page.resultRef}
        </dd>
        <dt className="text-muted-foreground">
          {translate("tool.output.range")}
        </dt>
        <dd dir="ltr" className="tabular-nums text-left">
          {page.count
            ? `${page.offset + 1}–${page.end} / ${page.totalChars}`
            : `0 / ${page.totalChars}`}
        </dd>
      </dl>
      <p className="text-muted-foreground">
        {page.nextOffset === null
          ? translate("tool.output.end")
          : translate("tool.output.more")}
        {page.nextOffset !== null && (
          <span className="ms-1">
            {translate("tool.output.nextOffset")}:{" "}
            <bdi className="tabular-nums">{page.nextOffset}</bdi>
          </span>
        )}
      </p>
      <div>
        <p className="mb-1.5 text-muted-foreground">
          {translate("tool.output.content")}
        </p>
        {page.count ? (
          <div
            dir="ltr"
            className="overflow-x-auto rounded-lg border border-border/70 bg-sandbox-bg p-3 text-start"
          >
            {page.isJson ? (
              <pre className="font-mono text-[11.5px] leading-relaxed">
                <HighlightedCode code={page.formatted} language="json" />
              </pre>
            ) : (
              <pre
                dir="auto"
                className="whitespace-pre-wrap break-words text-start font-mono text-[11.5px] leading-relaxed"
              >
                {page.formatted}
              </pre>
            )}
          </div>
        ) : (
          <p className="text-muted-foreground">
            {translate("tool.output.empty")}
          </p>
        )}
      </div>
    </div>
  );
}

function ToolAccessDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const access = toolAccessDetails(tc.output);
  const fields = [
    ["tool.access.requested", access.requested],
    ["tool.access.requiredStep", access.requiredTools],
    ["tool.access.loaded", access.loaded],
    ["tool.access.alreadyLoaded", access.alreadyLoaded],
  ] as const;
  return (
    <div className="space-y-2 text-[12.5px]">
      {fields
        .filter(([, names]) => names.length)
        .map(([label, names]) => (
          <div key={label}>
            <p className="text-muted-foreground">{translate(label)}</p>
            <p
              dir="ltr"
              className="font-mono text-foreground break-words text-left"
            >
              {names.join(", ")}
            </p>
          </div>
        ))}
      <p
        className={
          tc.status === "warning" ? "text-warning" : "text-muted-foreground"
        }
      >
        {translate(
          tc.status === "running"
            ? "tool.access.loadingInfo"
            : access.readRequired
              ? "tool.access.readRequiredInfo"
              : access.deferred
                ? "tool.access.deferredInfo"
                : "tool.access.loadInfo",
        )}
      </p>
      {!access.requested.length && tc.output && (
        <pre
          dir="ltr"
          className="whitespace-pre-wrap break-words text-start text-muted-foreground"
        >
          {tc.output}
        </pre>
      )}
    </div>
  );
}

function FileToolDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const displayedContent = tc.fileContent
    ? formatWorkspaceTreeOutput(tc.fileContent)
    : "";
  const highlightContent =
    (tc.type === "file_read" || tc.type === "file_write") &&
    Boolean(tc.filePath) &&
    tc.filePath !== "/workspace";
  const canOpen = Boolean(tc.filePath) && tc.filePath !== "/workspace";
  const openFile = async () => {
    if (!tc.filePath || !canOpen) return;
    useUIStore.getState().setRightPanelOpen(true);
    useUIStore.getState().setRightPanelTab("code");
    await useSandboxStore.getState().fetchFileContent(tc.filePath);
  };
  const diffLines = tc.diff?.split("\n") ?? [];
  return (
    <div className="space-y-2">
      {tc.diff && (
        <div className="overflow-hidden rounded-lg border border-border/70">
          <div className={toolFrameHeader}>
            {translate("tool.detail.diff")}
            {canOpen && (
              <button
                type="button"
                onClick={() => void openFile()}
                className="shrink-0 rounded font-medium text-foreground underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
              >
                {translate("tool.detail.openFiles")}
              </button>
            )}
          </div>
          <pre className="max-h-80 overflow-auto bg-sandbox-bg p-3 font-mono text-[11.5px] leading-relaxed">
            {diffLines.map((line, index) => (
              <span
                key={`${index}-${line}`}
                className={cn(
                  "block min-h-lh whitespace-pre",
                  line.startsWith("---") ||
                    (line.startsWith("-") && !line.startsWith("---"))
                    ? "bg-danger/5 text-danger"
                    : line.startsWith("+++") || line.startsWith("+")
                      ? "bg-success/5 text-success"
                      : "text-muted-foreground",
                )}
              >
                {line}
              </span>
            ))}
          </pre>
        </div>
      )}
      {displayedContent && (
        <div className="overflow-hidden rounded-lg border border-border/70">
          <div className={toolFrameHeader}>
            {tc.type === "file_write"
              ? translate("tool.detail.writtenContent")
              : translate("tool.detail.result")}
            {!tc.diff && canOpen && (
              <button
                type="button"
                onClick={() => void openFile()}
                className="shrink-0 rounded font-medium text-foreground underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
              >
                {translate("tool.detail.openFiles")}
              </button>
            )}
          </div>
          <pre className="max-h-80 overflow-auto bg-sandbox-bg p-3 font-mono text-[11.5px] leading-relaxed text-foreground/80">
            {highlightContent ? (
              <HighlightedCode code={displayedContent} filePath={tc.filePath} />
            ) : (
              displayedContent
            )}
          </pre>
        </div>
      )}
      {tc.error && <p className="text-[11.5px] text-danger">{tc.error}</p>}
    </div>
  );
}

function PreviewToolDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const openPreview = () => {
    if (tc.previewUrl)
      useSandboxStore.getState().selectPreview(tc.previewUrl, tc.previewPort);
    useUIStore.getState().setRightPanelOpen(true);
    useUIStore.getState().setRightPanelTab("preview");
  };
  return (
    <div className="space-y-2">
      {tc.code && <CodeExecDetail tc={tc} />}
      {tc.previewUrl && (
        <Button size="sm" variant="outline" onClick={openPreview}>
          {translate("tool.detail.openPreview")}
          {tc.previewPort
            ? ` · ${translate("tool.detail.port", { port: tc.previewPort })}`
            : ""}
        </Button>
      )}
    </div>
  );
}

function WebSearchDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  return (
    <div className="space-y-2">
      {tc.status === "running" && (
        <div className="flex items-center gap-2">
          <Loader2 className="w-3 h-3 animate-spin text-muted-foreground" />
          <span className="text-[11.5px] text-muted-foreground">
            {translate("tool.websearch.running")}
          </span>
        </div>
      )}
      {tc.webResults && tc.webResults.length > 0 && (
        <div className="divide-y divide-border/50 overflow-hidden rounded-lg border border-border/70 bg-card">
          {tc.webResults.map((r, i) => (
            <div
              key={i}
              className="p-2.5 hover:bg-surface-hover/50 transition-colors cursor-pointer"
            >
              <div className="flex items-start gap-2.5">
                <span className="text-[11px] text-muted-foreground tabular-nums shrink-0 mt-1 font-mono">
                  {i + 1}
                </span>
                <div className="min-w-0">
                  <p
                    dir="auto"
                    className="align-interface text-[12.5px] font-medium text-foreground truncate"
                  >
                    {r.title}
                  </p>
                  <p
                    dir="auto"
                    className="align-interface text-[11.5px] text-muted-foreground line-clamp-2 mt-0.5 leading-relaxed"
                  >
                    {r.snippet}
                  </p>
                  <p
                    dir="auto"
                    className="align-interface text-[11px] text-primary/60 truncate mt-1"
                  >
                    {r.url}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function VisionDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  return (
    <div className="space-y-2">
      {tc.status === "running" && (
        <div className="flex items-center gap-2">
          <Loader2 className="w-3 h-3 animate-spin text-muted-foreground" />
          <span className="text-[11.5px] text-muted-foreground">
            {translate("tool.detail.analyzingVision")}
          </span>
        </div>
      )}
      {tc.imageDescription && (
        <div>
          <p className="text-[11px] text-muted-foreground mb-1">
            {translate("tool.detail.visionDescription")}
          </p>
          <p className="text-[12.5px] text-foreground/85 leading-relaxed">
            {tc.imageDescription}
          </p>
        </div>
      )}
      {tc.ocrText && (
        <div>
          <p className="mb-1 text-[11px] text-muted-foreground">
            {translate("artifacts.ocr")}
          </p>
          <p
            dir="auto"
            className="whitespace-pre-wrap break-words rounded-lg border border-border/70 bg-card px-3 py-2 text-[12.5px] leading-relaxed text-foreground/85"
          >
            {tc.ocrText}
          </p>
        </div>
      )}
      {tc.status === "error" && (
        <p
          role="alert"
          className="whitespace-pre-wrap text-[11.5px] text-danger"
        >
          {tc.error || tc.output || tc.title}
        </p>
      )}
    </div>
  );
}

function CodeExecDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const isCoder = tc.agent === "coder" || Boolean(tc.toolName);
  const coderOutput = isCoder
    ? presentCoderToolOutput(tc.output, {
        toolName: tc.toolName,
        title: tc.title,
        exitCode: tc.exitCode,
      })
    : null;
  const output = coderOutput ? "" : formatCodeExecOutput(tc.output);

  return (
    <div className="space-y-2">
      {tc.status === "running" && (
        <div className="flex items-center gap-2">
          <Loader2 className="w-3 h-3 animate-spin text-muted-foreground" />
          <span className="text-[11.5px] text-muted-foreground">
            {translate("tool.detail.executingCode")}
          </span>
        </div>
      )}
      {tc.code && (
        <div className="overflow-hidden rounded-lg border border-border/70">
          <div className={toolFrameHeader}>{tc.language ?? "code"}</div>
          <pre className="max-h-80 overflow-auto bg-sandbox-bg p-3 font-mono text-[11.5px] leading-relaxed text-foreground/80">
            <HighlightedCode
              code={tc.code}
              language={tc.language ?? "python"}
            />
          </pre>
        </div>
      )}
      {coderOutput && <CoderToolResultDetail result={coderOutput} />}
      {output && (
        <div className="overflow-hidden rounded-lg border border-border/70">
          <div className={toolFrameHeader}>
            {translate("tool.detail.output")}
            {tc.exitCode !== undefined && (
              <span
                className={cn(
                  "text-[11px] px-1.5 py-0.5 rounded font-medium tabular-nums",
                  tc.exitCode === 0
                    ? "bg-success/10 text-success"
                    : "bg-danger/10 text-danger",
                )}
              >
                {translate("tool.detail.exitCode", { code: tc.exitCode })}
              </span>
            )}
          </div>
          <pre className="max-h-80 overflow-auto bg-sandbox-bg p-3 font-mono text-[11.5px] leading-relaxed text-foreground/80">
            {output}
          </pre>
        </div>
      )}
    </div>
  );
}

function CoderCheckRow({ check }: { check: CoderCheck }) {
  const icon =
    check.status === "passed" ? (
      <Check className="h-3.5 w-3.5 shrink-0 text-success" />
    ) : check.status === "failed" ? (
      <XCircle className="h-3.5 w-3.5 shrink-0 text-danger" />
    ) : (
      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-muted-foreground" />
    );
  return (
    <li className="rounded-lg border border-border/70 bg-card px-3 py-2">
      <div className="flex items-start gap-2">
        <span className="mt-0.5">{icon}</span>
        <div className="min-w-0 flex-1">
          <p className="break-words font-mono text-[11.5px] text-foreground/90">
            {check.command || check.label}
          </p>
          {check.output && (
            <pre className="mt-1.5 max-h-36 overflow-auto whitespace-pre-wrap break-words text-[11px] leading-relaxed text-muted-foreground">
              {check.output}
            </pre>
          )}
        </div>
      </div>
    </li>
  );
}

function CoderToolResultDetail({
  result,
}: {
  result: NonNullable<ReturnType<typeof presentCoderToolOutput>>;
}) {
  const translate = useT();
  return (
    <div className="space-y-3">
      <p className="text-[12.5px] font-medium text-foreground">
        {result.plan
          ? translate("tool.coder.plan.saved", {
              count: result.plan.steps.length,
            })
          : result.summaryText
            ? translate(result.summaryText.key, result.summaryText.params)
            : result.summary}
      </p>
      {result.plan && (
        <div className="space-y-3">
          <p className="text-[11px] text-muted-foreground">
            {translate("tool.coder.plan.disclaimer")}
          </p>
          <ol className="space-y-2">
            {result.plan.steps.map((step, index) => (
              <li key={index} className="flex items-start gap-2 text-[12px]">
                {step.status === "completed" ? (
                  <Check
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                ) : step.status === "in_progress" ? (
                  <Play
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                ) : (
                  <Circle
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground"
                    aria-hidden="true"
                  />
                )}
                <div className="min-w-0">
                  <p className="whitespace-pre-wrap break-words text-foreground/90">
                    {step.task}
                  </p>
                  <span
                    className={cn(
                      "text-[11px]",
                      step.status === "in_progress"
                        ? "text-primary"
                        : "text-muted-foreground",
                    )}
                  >
                    {translate(`tool.coder.plan.${step.status}`)}
                  </span>
                </div>
              </li>
            ))}
          </ol>
          <div className="border-s-2 border-primary/50 ps-3">
            <p className="mb-1 text-[11px] font-medium text-muted-foreground">
              {translate("tool.coder.plan.nextAction")}
            </p>
            <p className="whitespace-pre-wrap break-words text-[12px] text-foreground">
              {result.plan.nextAction}
            </p>
          </div>
          {result.plan.notes && (
            <div>
              <p className="mb-1 text-[11px] font-medium text-muted-foreground">
                {translate("tool.coder.plan.notes")}
              </p>
              <p className="whitespace-pre-wrap break-words text-[12px] text-foreground/80">
                {result.plan.notes}
              </p>
            </div>
          )}
          {result.plan.files.length > 0 && (
            <div>
              <p className="mb-1 text-[11px] font-medium text-muted-foreground">
                {translate("tool.coder.plan.files")}
              </p>
              <ul className="space-y-1">
                {result.plan.files.map((path) => (
                  <li
                    key={path}
                    className="break-all font-mono text-[11.5px] text-foreground/80"
                  >
                    {path}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {result.files.length > 0 && (
        <div>
          <p className="mb-1.5 text-[11px] font-medium text-muted-foreground">
            {translate("tool.coder.files")}
          </p>
          <ul className="space-y-1">
            {result.files.map((path) => (
              <li
                key={path}
                className="flex min-w-0 items-center gap-2 rounded-lg border border-border/70 px-2.5 py-1.5"
              >
                <FileCode className="h-3.5 w-3.5 shrink-0 text-primary" />
                <span
                  dir="auto"
                  className="align-interface truncate font-mono text-[11.5px] text-foreground/85"
                >
                  {path}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {result.checks.length > 0 && (
        <div>
          <p className="mb-1.5 text-[11px] font-medium text-muted-foreground">
            {translate("tool.coder.checks")}
          </p>
          <ul className="space-y-1.5">
            {result.checks.map((check, index) => (
              <CoderCheckRow
                key={`${check.command || check.label}-${index}`}
                check={check}
              />
            ))}
          </ul>
        </div>
      )}
      {result.facts.length > 0 && (
        <dl className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
          {result.facts.map((fact) => (
            <div key={`${fact.label}-${fact.value}`} className="min-w-0">
              <dt className="text-[11px] text-muted-foreground">
                {FACT_TEXTS[fact.label]
                  ? translate(FACT_TEXTS[fact.label])
                  : fact.label}
              </dt>
              <dd
                dir="auto"
                className="align-interface truncate text-[11.5px] text-foreground/85"
              >
                {VALUE_TEXTS[`${fact.label} ${fact.value}`]
                  ? translate(VALUE_TEXTS[`${fact.label} ${fact.value}`])
                  : fact.value}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {result.stdout && (
        <CoderOutputSection
          label={translate("tool.detail.output")}
          content={result.stdout}
        />
      )}
      {result.stderr && (
        <CoderOutputSection
          label={translate("tool.coder.errors")}
          content={result.stderr}
          danger
        />
      )}
    </div>
  );
}

function CoderOutputSection({
  label,
  content,
  danger = false,
}: {
  label: string;
  content: string;
  danger?: boolean;
}) {
  return (
    <div className="overflow-hidden rounded-lg border border-border/70">
      <p className={toolFrameHeader}>{label}</p>
      <pre
        className={cn(
          "max-h-80 overflow-auto whitespace-pre-wrap break-words bg-sandbox-bg p-3 font-mono text-[11.5px] leading-relaxed",
          danger ? "text-danger" : "text-foreground/80",
        )}
      >
        {content}
      </pre>
    </div>
  );
}

function VideoGenDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  return (
    <div className="space-y-3">
      {tc.status === "running" && (
        <p role="status" className="text-xs text-muted-foreground">
          {tc.progress?.stage || tc.output || translate("tool.video.running")}
          {tc.progress &&
            tc.progress.total > 0 &&
            ` · ${tc.progress.completed}/${tc.progress.total}`}
        </p>
      )}
      {tc.status === "error" && (
        <p role="alert" className="text-xs text-danger">
          {tc.error || tc.output}
        </p>
      )}
      {tc.genResults?.map((result, index) => {
        const video = chatVideoResult(result);
        if (!video) return null;
        return (
          <div key={result.id || index} className="max-w-xl space-y-2">
            <VideoPlayer
              src={video.media}
              label={result.title || translate("tool.video.done")}
            />
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <a
                className="inline-flex items-center gap-1.5 hover:underline"
                href={video.download}
                download
              >
                <Download className="h-3.5 w-3.5" />
                {translate("studio.video.download")}
              </a>
              <a
                className="text-muted-foreground hover:underline"
                href={video.studio}
              >
                {translate("tool.video.openStudio")}
              </a>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ImageGenDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const openViewer = useImageViewerStore((s) => s.open);
  const images = (tc.genResults ?? [])
    .filter((r) => r.type === "image" && r.data)
    .map((r, i) => ({
      src: `data:image/png;base64,${r.data}`,
      originalSrc: r.original_data
        ? `data:image/png;base64,${r.original_data}`
        : undefined,
      filename: r.filename || `generated-${i + 1}.png`,
    }));
  return (
    <div className="space-y-2">
      {tc.status === "warning" && tc.output && (
        <p className="text-[11.5px] text-muted-foreground whitespace-pre-wrap">
          {tc.output}
        </p>
      )}
      {tc.status === "running" && (
        <p role="status" className="text-xs text-muted-foreground">
          {tc.progress?.stage || tc.output || translate("tool.image.running")}
          {tc.progress &&
            tc.progress.total > 0 &&
            ` · ${tc.progress.completed}/${tc.progress.total}`}
        </p>
      )}
      {tc.imageDescription && (
        <p className="text-[11.5px] text-muted-foreground italic">
          &quot;{tc.imageDescription}&quot;
        </p>
      )}
      {tc.genResults && tc.genResults.length > 0 && (
        <div className="space-y-2">
          {tc.genResults.map(
            (r, i) =>
              r.type === "image" && (
                <div
                  key={i}
                  className="overflow-hidden rounded-lg border border-border/70"
                >
                  <div className={toolFrameHeader}>
                    {translate("tool.detail.numberedResult", { number: i + 1 })}
                  </div>
                  <div className="p-3 text-center bg-sandbox-bg">
                    <button
                      type="button"
                      className="cursor-zoom-in rounded-md focus-visible:ring-2 focus-visible:ring-ring"
                      aria-label={translate("chat.image.open", {
                        filename: r.filename || "generated.png",
                      })}
                      onClick={(event) =>
                        openViewer(
                          images,
                          images.findIndex(
                            (image) =>
                              image.src === `data:image/png;base64,${r.data}`,
                          ),
                          event.currentTarget,
                        )
                      }
                    >
                      <img
                        src={`data:image/png;base64,${r.data}`}
                        alt={
                          tc.imageDescription || translate("tool.image.done")
                        }
                        className="mx-auto rounded-md max-h-64"
                      />
                    </button>
                  </div>
                </div>
              ),
          )}
        </div>
      )}
      {tc.error && <p className="text-[11.5px] text-danger">{tc.error}</p>}
    </div>
  );
}

// ─── Report Deliverable Badge ────────────────────────────────────────

function ReportDeliverableBadge({
  filename,
  format,
  downloadUrl,
  label,
  onView,
}: {
  filename: string;
  format: string;
  downloadUrl: string;
  label?: string;
  onView?: () => void;
}) {
  const translate = useT();
  const isPptx = format === "pptx";
  const isXlsx = format === "xlsx";
  const displayLabel =
    label ??
    (isPptx
      ? translate("tool.detail.presentation")
      : isXlsx
        ? translate("tool.detail.spreadsheet")
        : translate("tool.detail.report"));
  const canView = Boolean(onView);
  const viewTitle = isPptx
    ? translate("tool.detail.viewPresentation")
    : isXlsx
      ? translate("tool.detail.viewSpreadsheet")
      : translate("tool.detail.viewDocument");

  return (
    <div className="flex items-center rounded-lg border border-border/60 bg-card px-2 transition-colors hover:bg-surface-hover/50 group">
      {/* Clickable area: icon + filename → downloads */}
      <a
        href={downloadUrl}
        download={filename}
        className="flex items-center gap-2.5 flex-1 min-w-0 ps-1.5 pe-1 py-1.5 cursor-pointer"
        title={translate("tool.detail.downloadFile", { filename })}
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-md bg-secondary text-muted-foreground shrink-0">
          <FileType className="h-3.5 w-3.5" />
        </span>
        <span className="flex-1 min-w-0">
          <span
            dir="auto"
            className="align-interface block text-[12.5px] font-medium text-foreground truncate"
          >
            {filename}
          </span>
          <span className="block text-[11px] text-muted-foreground">
            {format} · {displayLabel}
          </span>
        </span>
      </a>

      {/* Action buttons — separate from download link */}
      <div className="flex items-center gap-0.5 pe-1 shrink-0">
        {canView && (
          <button
            onClick={onView}
            aria-label={viewTitle}
            title={viewTitle}
            className="w-7 h-7 rounded-md flex items-center justify-center text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors"
          >
            <Eye className="w-3.5 h-3.5" />
          </button>
        )}
        <a
          href={downloadUrl}
          download={filename}
          aria-label={translate("tool.detail.download")}
          title={translate("tool.detail.download")}
          className="w-7 h-7 rounded-md flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-surface-hover transition-colors"
        >
          <Download className="w-3.5 h-3.5" />
        </a>
      </div>
    </div>
  );
}

function ReportGenDetail({
  tc,
  canViewPptx,
  onViewPptx,
}: {
  tc: ToolCallResult;
  canViewPptx: boolean;
  onViewPptx: (
    reportId: string,
    filename: string,
    downloadUrl: string,
    format: ViewerFormat,
    artifactVersion?: PinnedArtifact,
  ) => void;
}) {
  const translate = useT();
  const deliverableResults =
    tc.genResults?.filter(
      (r) =>
        r.type === "report" || r.type === "presentation" || r.type === "excel",
    ) ?? [];
  // During "running" phase, detect via title since genResults aren't set yet
  const titleLower = (tc.title || "").toLowerCase();
  const generatingLabel = titleLower.includes("pptx")
    ? translate("tool.presentation.running")
    : titleLower.includes("excel")
      ? translate("tool.spreadsheet.running")
      : translate("tool.report.running");

  return (
    <div className="space-y-2">
      {tc.status === "running" && (
        <div className="flex items-center gap-2">
          <Loader2 className="w-3 h-3 animate-spin text-muted-foreground" />
          <span className="text-[11.5px] text-muted-foreground">
            {tc.progress?.stage === "writing_chapters"
              ? translate("tool.report.chapters", {
                  completed: tc.progress.completed,
                  total: tc.progress.total,
                })
              : generatingLabel}
          </span>
        </div>
      )}
      {deliverableResults.length > 0 && (
        <div className="space-y-1.5">
          {deliverableResults.map((r, i) => {
            const fmt = (r.format as ViewerFormat) ?? "pptx";
            // PDFs are rasterized server-side without LibreOffice, so the
            // eye button is always offered; PPTX/DOCX/XLSX need LibreOffice
            // (XLSX workbooks are converted to paginated PDF by soffice —
            // the workbook's print setup controls the pagination).
            const temporary = r.download_url?.startsWith(
              "/api/chat/temporary/",
            );
            const viewable =
              !temporary && !!r.report_id && (fmt === "pdf" || canViewPptx);
            return (
              <div key={i} className="space-y-2">
                <ReportDeliverableBadge
                  key={i}
                  filename={r.filename ?? "report"}
                  format={r.format ?? "pdf"}
                  downloadUrl={r.download_url ?? "#"}
                  label={
                    r.type === "presentation"
                      ? translate("tool.detail.presentation")
                      : r.type === "excel"
                        ? translate("tool.detail.spreadsheet")
                        : translate("tool.detail.report")
                  }
                  onView={
                    viewable
                      ? () =>
                          onViewPptx(
                            r.report_id!,
                            r.filename ?? `report.${fmt}`,
                            r.download_url ?? "#",
                            fmt,
                            r.artifact_id && r.version
                              ? {
                                  artifact_id: r.artifact_id,
                                  version: r.version,
                                }
                              : undefined,
                          )
                      : undefined
                  }
                />
                {r.artifact_id && !temporary && (
                  <Link
                    className="inline-flex text-xs text-primary hover:underline"
                    to={`/workspace/artifacts/${r.artifact_id}${r.version ? `?version=${r.version}` : ""}`}
                  >
                    {translate("artifacts.open")}
                  </Link>
                )}
              </div>
            );
          })}
        </div>
      )}
      {tc.status === "running" && tc.progress?.stage === "writing_chapters" && (
        <progress
          className="w-full h-1 accent-primary"
          value={tc.progress.completed}
          max={Math.max(1, tc.progress.total)}
          aria-label={translate("tool.report.chapters", {
            completed: tc.progress.completed,
            total: tc.progress.total,
          })}
        />
      )}
      {tc.error && <p className="text-[11.5px] text-danger">{tc.error}</p>}
    </div>
  );
}

function GenericToolDetail({ tc }: { tc: ToolCallResult }) {
  const translate = useT();
  const temporary = useChatStore((state) =>
    state.conversations.some(
      (chat) => chat.id === state.activeConversationId && chat.temporary,
    ),
  );
  if (tc.type === "artifact" && tc.status === "running" && tc.progress) {
    const progress = tc.progress;
    return (
      <div
        className="space-y-2 text-sm text-muted-foreground"
        aria-live="polite"
      >
        <span>
          {translate(`artifacts.summary.${progress.stage}`)} ·{" "}
          {progress.completed} / {progress.total}
        </span>
        <progress
          className="w-full h-1 accent-primary"
          value={progress.completed}
          max={Math.max(1, progress.total)}
        />
      </div>
    );
  }
  if (tc.type === "artifact" && tc.output) {
    const citations = temporary ? [] : artifactCitationLocations(tc.output);
    let output = tc.output;
    try {
      output = JSON.stringify(JSON.parse(output), null, 2);
    } catch {}
    return (
      <div className="space-y-3">
        <pre
          dir="ltr"
          className="overflow-x-auto rounded-lg border border-border/70 bg-sandbox-bg p-3 text-start font-mono text-[11.5px] leading-relaxed text-foreground/80"
        >
          <HighlightedCode code={output} language="json" />
        </pre>
        {citations.length > 0 && (
          <ul className="flex flex-col items-start gap-1">
            {citations.map((source) => (
              <li key={source.artifact?.section_id} className="max-w-full">
                <SourceAction {...source} label={source.title} />
              </li>
            ))}
          </ul>
        )}
        {tc.genResults
          ?.filter((r) => r.artifact_id)
          .map((r) =>
            r.download_url?.startsWith("/api/chat/temporary/") ? (
              <ReportDeliverableBadge
                key={r.report_id}
                filename={r.filename ?? "report"}
                format={r.format ?? "pdf"}
                downloadUrl={r.download_url}
                label={r.title ?? translate("tool.detail.report")}
              />
            ) : (
              <Link
                key={r.artifact_id}
                className="inline-flex text-sm text-primary hover:underline"
                to={`/workspace/artifacts/${r.artifact_id}${r.version ? `?version=${r.version}` : ""}`}
              >
                {r.title} · {translate("artifacts.open")}
              </Link>
            ),
          )}
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2">
      <StatusDot status={tc.status} />
      <span className="text-[12.5px] text-muted-foreground">{tc.title}</span>
    </div>
  );
}

// ─── Block Renderer ─────────────────────────────────────────────────

function BlockView({
  block,
  conversationId,
  isStreaming,
  interrupted,
  canViewPptx,
  onViewPptx,
}: {
  block: MessageBlock;
  conversationId: string;
  isStreaming: boolean;
  interrupted: boolean;
  canViewPptx: boolean;
  onViewPptx: (
    reportId: string,
    filename: string,
    downloadUrl: string,
    format: ViewerFormat,
    artifactVersion?: PinnedArtifact,
  ) => void;
}) {
  switch (block.type) {
    case "thinking":
      return <ThinkingBlockView block={block} />;
    case "text":
      return <TextBlockView block={block} isStreaming={isStreaming} />;
    case "tool_call":
      return (
        <ToolCallBlockView
          block={block}
          conversationId={conversationId}
          isStreaming={isStreaming}
          interrupted={interrupted}
          canViewPptx={canViewPptx}
          onViewPptx={onViewPptx}
        />
      );
    case "error":
      return <ErrorBlockView block={block} />;
    default:
      return null;
  }
}

// ─── Response Time ────────────────────────────────────────────────

function formatResponseTime(ms: number): string {
  const safeMs = Math.max(0, ms);
  if (safeMs < 1000) return `${Math.round(safeMs)}ms`;
  const seconds = safeMs / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}m ${secs}s`;
}

// ─── Message Bubble ──────────────────────────────────────────────

/** Drawn again only when its own message changes: while an answer is written,
 * the other messages of a long chat stay as they are. */
export const MessageBubble = memo(function MessageBubble({
  message,
  conversationId,
}: {
  message: Message;
  conversationId: string;
}) {
  const [copied, setCopied] = useState(false);
  const [isReading, setIsReading] = useState(false);
  const [readingState, setReadingState] = useState<ReadingState>({
    loading: true,
    paused: false,
    canSeek: false,
    speed: 1,
  });
  const translate = useT();
  const speechRef = useRef<ReadAloudPlayer | null>(null);
  useEffect(() => () => speechRef.current?.stop(), []);
  const isAssistant = message.role === "assistant";

  const location = useLocation();
  const { pathname } = location;
  const libreOfficeAvailable = useLibreOffice();
  const [viewingPptx, setViewingPptx] = useState<FilePreview | null>(null);
  const openFilePreview = (file: FilePreview) => {
    if (
      window.matchMedia("(min-width: 768px)").matches &&
      !pathname.startsWith("/learn/notebooks/")
    ) {
      useUIStore
        .getState()
        .openSideTab({ kind: "file", file }, sideTabRouteKey(location));
    } else setViewingPptx(file);
  };

  const handleCopy = useCallback(async () => {
    if (!(await copyText(message.content))) return;
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }, [message.content]);

  const handleReadAloud = useCallback(() => {
    if (isReading) {
      speechRef.current?.stop();
      setIsReading(false);
      return;
    }

    speechRef.current ??= new ReadAloudPlayer();
    setIsReading(true);
    void speechRef.current.play(
      message.content,
      () => setIsReading(false),
      setReadingState,
    );
  }, [message.content, isReading]);

  const [changingVersion, setChangingVersion] = useState(false);
  const [versionError, setVersionError] = useState(false);
  const [retryError, setRetryError] = useState("");
  const chatBusy = useChatStore(
    (state) =>
      state.isChangingBranch ||
      isChatStreaming(state.conversations, conversationId),
  );
  const handleRegenerate = useCallback(async () => {
    const { conversations, isChangingBranch } = useChatStore.getState();
    if (
      isChatStreaming(conversations, conversationId) ||
      isChangingBranch ||
      changingVersion
    )
      return;
    speechRef.current?.stop();
    setIsReading(false);
    setChangingVersion(true);
    try {
      const store = useChatStore.getState();
      const conv = store.conversations.find((c) => c.id === conversationId);
      const shown = conv?.messages ?? [];
      const index = shown.findIndex((m) => m.id === message.id);
      const question = shown[index - 1];
      if (!conv || question?.role !== "user") return;
      const setMessages = (messages: Message[]) =>
        useChatStore.setState((s) => ({
          conversations: s.conversations.map((c) =>
            c.id === conversationId ? { ...c, messages } : c,
          ),
        }));
      setRetryError("");
      if (
        conversationId.startsWith("local-") ||
        (conv.temporary && filesNeverArrived(conv, index))
      ) {
        // Never reached the server: only this page knows the question.
        setMessages(shown.filter((m) => m !== question && m.id !== message.id));
      } else if (!(await store.loadMessages(conversationId))) {
        // Resolving message IDs needs the server; the chat stays as it is.
        setRetryError("errors.offline");
        return;
      }
      const saved =
        useChatStore
          .getState()
          .conversations.find((c) => c.id === conversationId)?.messages ?? [];
      const plan = retryPlan(shown, saved, index);
      if (
        plan === "send" &&
        question.hasDocument &&
        !question.localDocumentFiles
      ) {
        // The files are gone from the page: keep the question to copy it.
        setMessages(shown);
        setRetryError("message.resendFiles");
        return;
      }
      const userMsg = plan === "send" ? question : saved[index - 1];
      window.dispatchEvent(
        new CustomEvent("regenerate-message", {
          detail: {
            content: userMsg.content,
            conversationId,
            ...(plan === "send"
              ? {
                  images: question.localImageFiles,
                  documents: question.localDocumentFiles,
                }
              : plan),
            selectedSourceIds: userMsg.selectedSourceIds,
            pinnedArtifact: userMsg.pinnedArtifact,
            selectedSourceTitles: userMsg.selectedSourceTitles,
          },
        }),
      );
    } finally {
      setChangingVersion(false);
    }
  }, [conversationId, message.id, changingVersion]);

  const selectVersion = async (index: number) => {
    if (chatBusy || changingVersion || !message.responseVersions?.[index])
      return;
    setChangingVersion(true);
    setVersionError(false);
    try {
      const conv = useChatStore
        .getState()
        .conversations.find((c) => c.id === conversationId);
      if (!conv?.temporary) {
        const response = await fetch(
          `/api/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(message.id)}/version`,
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ index }),
          },
        );
        if (!response.ok) throw new Error("Could not select response version");
      }
      speechRef.current?.stop();
      setIsReading(false);
      useChatStore.getState().updateMessage(conversationId, message.id, {
        ...message.responseVersions[index],
        id: message.id,
        responseVersions: message.responseVersions,
        responseVersionIndex: index,
      });
    } catch {
      setVersionError(true);
    } finally {
      setChangingVersion(false);
    }
  };

  const [editing, setEditing] = useState(false);
  const [editContent, setEditContent] = useState(message.content);
  const [branchBusy, setBranchBusy] = useState(false);
  const [branchError, setBranchError] = useState(false);
  const lastUserWithoutReply = useChatStore(
    (state) =>
      state.conversations
        .find((c) => c.id === conversationId)
        ?.messages.slice(-1)[0]?.id === message.id,
  );
  const promptIndex =
    message.promptVersions?.findIndex((v) => v.id === message.id) ?? 0;

  const generateEditedReply = (userId: string) => {
    const user = useChatStore
      .getState()
      .conversations.find((c) => c.id === conversationId)
      ?.messages.find((m) => m.id === userId);
    if (!user) return;
    window.dispatchEvent(
      new CustomEvent("regenerate-message", {
        detail: {
          content: user.content,
          conversationId,
          reuseUserMessageId: user.id,
          selectedSourceIds: user.selectedSourceIds,
          pinnedArtifact: user.pinnedArtifact,
          selectedSourceTitles: user.selectedSourceTitles,
        },
      }),
    );
  };

  const saveEdit = async () => {
    if (
      chatBusy ||
      branchBusy ||
      !editContent.trim() ||
      editContent === message.content
    )
      return;
    setBranchBusy(true);
    setBranchError(false);
    try {
      const userId = await useChatStore
        .getState()
        .editUserMessage(conversationId, message.id, editContent);
      setEditing(false);
      generateEditedReply(userId);
    } catch {
      setBranchError(true);
    } finally {
      setBranchBusy(false);
    }
  };

  const switchPrompt = async (index: number) => {
    const target = message.promptVersions?.[index];
    if (!target || chatBusy || branchBusy) return;
    setBranchBusy(true);
    setBranchError(false);
    try {
      await useChatStore
        .getState()
        .selectUserBranch(conversationId, message.id, target.id);
    } catch {
      setBranchError(true);
    } finally {
      setBranchBusy(false);
    }
  };

  // Calculate response time for assistant messages
  // Prefer DB-persisted generationDuration, fallback to frontend-computed time
  const responseTime = isAssistant
    ? message.generationDuration != null
      ? formatResponseTime(message.generationDuration * 1000)
      : message.completedAt && message.createdAt
        ? formatResponseTime(message.completedAt - message.createdAt)
        : null
    : null;

  // ─── User Message ─────────────────────────────────────────────
  if (!isAssistant) {
    const { command, remainingContent } =
      message.role === "user" && message.modality !== "voice"
        ? parseSlashCommand(message.content)
        : { command: null, remainingContent: message.content };
    return (
      <div className="flex justify-end animate-fade-in group">
        <div className="relative max-w-[85%] md:max-w-[75%]">
          {/* Shrug overlay */}
          {(message.shrugOverlay || command?.shrug) && (
            <div className="text-center mb-1.5">
              <span
                className="text-[28px] leading-none font-medium select-none"
                style={{ color: "var(--color-primary)" }}
              >
                ¯\_(ツ)_/¯
              </span>
            </div>
          )}
          {(message.hasDocument || message.modality === "voice") && (
            <div className="flex gap-1.5 mb-1.5 justify-end">
              {message.modality === "voice" && (
                <span
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/10 text-[11px] font-medium text-primary"
                  title={t("voice.message.voiceSent")}
                >
                  <Mic className="w-2.5 h-2.5" />
                  {t("voice.message.voiceSent")}
                </span>
              )}
              {message.hasDocument && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-secondary text-[11px] font-medium text-muted-foreground">
                  <FileText className="w-2.5 h-2.5" />
                  {message.documentCount === 1
                    ? translate("message.oneDocument")
                    : translate("message.documentCount", {
                        count: message.documentCount ?? 0,
                      })}
                </span>
              )}
            </div>
          )}
          {/* Inline document digestion progress — shown when the user
              uploaded docs via chat and the backend is streaming
              document_digest_* SSE events. Renders a compact progress
              bar per file so the user sees real-time feedback in the
              conversation itself, not just in the right-panel terminal. */}
          {message.digestProgress && message.digestProgress.length > 0 && (
            <DigestProgressIndicator items={message.digestProgress} />
          )}
          {editing && (
            <div className="w-[min(36rem,75vw)] rounded-xl border border-border bg-secondary p-3 space-y-3">
              <textarea
                dir={textDirection(editContent)}
                autoFocus
                aria-label={translate("message.editPrompt")}
                value={editContent}
                onChange={(event) => setEditContent(event.target.value)}
                disabled={branchBusy}
                rows={4}
                maxLength={100000}
                className={cn(fieldClass, "w-full resize-y p-3")}
              />
              <div className="flex justify-end gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setEditing(false);
                    setBranchError(false);
                  }}
                  disabled={branchBusy}
                >
                  {translate("message.cancelEdit")}
                </Button>
                <Button
                  size="sm"
                  onClick={() => void saveEdit()}
                  disabled={
                    branchBusy ||
                    chatBusy ||
                    !editContent.trim() ||
                    editContent === message.content
                  }
                >
                  {branchBusy && (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  )}
                  {translate("message.saveAndSend")}
                </Button>
              </div>
            </div>
          )}
          {!editing &&
          (remainingContent || command || message.selectedSourceIds?.length) ? (
            <div
              className={cn(
                "ms-auto w-fit max-w-full rounded-xl bg-secondary px-4 py-2.5",
                command && "ring-1 ring-inset ring-primary/20",
              )}
            >
              {command && (
                <span
                  dir="ltr"
                  className="inline-flex items-center gap-1.5 rounded-md bg-primary/10 px-2 py-1 font-mono text-xs font-medium text-primary [&_svg]:size-3.5"
                >
                  {command.icon}/{command.name}
                </span>
              )}
              {!!message.selectedSourceIds?.length && (
                <SelectedCommandSources
                  ids={message.selectedSourceIds}
                  titles={message.selectedSourceTitles}
                  conversationId={conversationId}
                />
              )}
              {(!command || remainingContent) && (
                <p
                  dir={textDirection(remainingContent)}
                  className={cn(
                    "whitespace-pre-wrap leading-relaxed [overflow-wrap:anywhere]",
                    command && "mt-1.5",
                  )}
                  style={{ fontSize: "var(--app-font-size)" }}
                >
                  {remainingContent}
                </p>
              )}
            </div>
          ) : null}
          {message.hasImage && (
            <MessageImages
              attachments={message.imageAttachments}
              files={message.localImageFiles}
              conversationId={conversationId}
            />
          )}
          {!editing && (
            <div
              className={cn(
                "absolute -bottom-7 end-0 flex items-center gap-1 text-muted-foreground transition-opacity group-hover:opacity-100 focus-within:opacity-100",
                (message.promptVersions?.length ?? 0) > 1
                  ? "opacity-100"
                  : "opacity-0",
              )}
            >
              <button
                onClick={handleCopy}
                className="rounded-md p-1 hover:bg-surface-hover"
                aria-label={translate("message.copy")}
                title={translate("message.copy")}
              >
                {copied ? (
                  <Check className="h-3.5 w-3.5 text-success" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
              </button>
              {message.role === "user" && (
                <button
                  disabled={chatBusy || branchBusy}
                  onClick={() => {
                    setEditContent(message.content);
                    setBranchError(false);
                    setEditing(true);
                  }}
                  title={translate("message.editPrompt")}
                  aria-label={translate("message.editPrompt")}
                  className="rounded-md p-1 hover:bg-surface-hover disabled:opacity-40"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
              )}
              {(message.promptVersions?.length ?? 0) > 1 && (
                <div
                  className="inline-flex items-center gap-1 text-xs tabular-nums"
                  aria-label={translate("message.promptVersions")}
                >
                  <button
                    disabled={chatBusy || branchBusy || promptIndex <= 0}
                    onClick={() => void switchPrompt(promptIndex - 1)}
                    aria-label={translate("message.previousPrompt")}
                    className="rounded p-1 hover:bg-surface-hover disabled:opacity-35"
                  >
                    <ChevronLeft className="rtl:rotate-180 h-3.5 w-3.5" />
                  </button>
                  <span aria-live="polite">
                    {promptIndex + 1} / {message.promptVersions!.length}
                  </span>
                  <button
                    disabled={
                      chatBusy ||
                      branchBusy ||
                      promptIndex >= message.promptVersions!.length - 1
                    }
                    onClick={() => void switchPrompt(promptIndex + 1)}
                    aria-label={translate("message.nextPrompt")}
                    className="rounded p-1 hover:bg-surface-hover disabled:opacity-35"
                  >
                    <ChevronRight className="rtl:rotate-180 h-3.5 w-3.5" />
                  </button>
                </div>
              )}
              {lastUserWithoutReply &&
                !chatBusy &&
                (message.promptVersions?.length ?? 0) > 1 && (
                  <button
                    disabled={branchBusy}
                    onClick={() => generateEditedReply(message.id)}
                    aria-label={translate("message.generateReply")}
                    title={translate("message.generateReply")}
                    className="rounded-md p-1 hover:bg-surface-hover disabled:opacity-40"
                  >
                    <Send className="h-3.5 w-3.5" />
                  </button>
                )}
            </div>
          )}
          {branchError && (
            <p role="alert" className="mt-2 text-xs text-danger">
              {translate("message.branchError")}
            </p>
          )}
        </div>
      </div>
    );
  }

  // ─── Assistant Message — render blocks in chronological order ──
  const blocks = message.blocks ?? [];
  const hasContent = blocks.length > 0 || message.content;
  const sourceList = blocks.find(
    (block) => block.toolCall?.toolName === "list_search_sources",
  )?.toolCall;

  return (
    <div className="animate-fade-in wrap-break-word">
      {sourceList ? (
        <SearchSourceCards
          output={sourceList.output ?? ""}
          title={sourceList.title}
          fallback={message.content}
          conversationId={conversationId}
        />
      ) : (
        blocks.map((block) => (
          <BlockView
            key={block.id}
            block={block}
            interrupted={message.completionStatus === "interrupted"}
            conversationId={conversationId}
            isStreaming={message.isStreaming}
            canViewPptx={libreOfficeAvailable}
            onViewPptx={(
              reportId,
              filename,
              downloadUrl,
              format,
              artifactVersion,
            ) =>
              openFilePreview({
                reportId,
                filename,
                downloadUrl,
                format,
                artifactVersion,
              })
            }
          />
        ))
      )}

      {/* Fallback: if no blocks but has content (e.g. loading from old data) */}
      {blocks.length === 0 && message.content && (
        <div
          dir={textDirection(message.content)}
          className={cn(
            "prose prose-sm dark:prose-invert max-w-none leading-relaxed",
            message.isStreaming && "streaming-cursor",
          )}
          style={{ fontSize: "var(--app-font-size)" }}
        >
          <MarkdownText text={message.content} />
        </div>
      )}

      {/* Streaming placeholder when no blocks yet */}
      {blocks.length === 0 &&
        !message.content &&
        message.isStreaming &&
        !message.activeActivities?.length && (
          <div className="flex items-center gap-2 text-muted-foreground py-1.5">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span className="text-[12.5px]">
              {translate("message.thinking")}
            </span>
          </div>
        )}

      {message.isStreaming &&
        message.activeActivities?.map((activity) => (
          <div
            key={activity}
            role="status"
            aria-live="polite"
            className="my-2 flex items-center gap-2 text-muted-foreground"
          >
            <Loader2
              aria-hidden="true"
              className="h-3.5 w-3.5 shrink-0 animate-spin"
            />
            <span className="text-[12.5px]">
              {translate(`chat.activity.${activity}`)}
            </span>
          </div>
        ))}

      {/* Persisted deliverables (from DB) — rendered as download badges.
          These are also rendered inline inside tool_call blocks via
          genResults, but we show them here as a fallback when the
          blocks don't contain the full genResults (e.g. after refresh
          if the tool_call block's genResults weren't persisted). */}
      {message.deliverables && message.deliverables.length > 0 && (
        <div className="mt-3 space-y-1.5">
          {message.deliverables.map((d, i) => (
            <ReportDeliverableBadge
              key={i}
              filename={d.filename}
              format={d.format}
              downloadUrl={d.download_url}
              onView={
                d.report_id &&
                !d.download_url.startsWith("/api/chat/temporary/") &&
                ["pdf", "docx", "pptx", "xlsx"].includes(d.format) &&
                (d.format === "pdf" || libreOfficeAvailable)
                  ? () =>
                      openFilePreview({
                        reportId: d.report_id!,
                        filename: d.filename,
                        downloadUrl: d.download_url,
                        format: (d.format as ViewerFormat) || "pptx",
                        artifactVersion:
                          d.artifact_id && d.version
                            ? { artifact_id: d.artifact_id, version: d.version }
                            : undefined,
                      })
                  : undefined
              }
            />
          ))}
        </div>
      )}

      {/* Action icons + response time — quiet meta row under the content */}
      {!message.isStreaming && hasContent && (
        <div className="flex flex-wrap items-center gap-0.5 mt-2">
          <button
            onClick={handleCopy}
            className="p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-surface-hover transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
            aria-label={translate("common.copy")}
            title={translate("common.copy")}
          >
            {copied ? (
              <Check className="w-3.5 h-3.5 text-success" />
            ) : (
              <Copy className="w-3.5 h-3.5" />
            )}
          </button>
          <button
            onClick={handleReadAloud}
            className={cn(
              "p-1.5 rounded-md transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
              isReading
                ? "text-primary bg-primary/10"
                : "text-muted-foreground hover:text-foreground hover:bg-surface-hover",
            )}
            title={translate(isReading ? "reading.stop" : "reading.start")}
            aria-label={translate(isReading ? "reading.stop" : "reading.start")}
          >
            <Volume2 className="w-3.5 h-3.5" />
          </button>
          {isReading && (
            <div
              role="group"
              aria-label={translate("reading.controls")}
              className="inline-flex h-6.5 items-center gap-0.5 text-muted-foreground"
            >
              {readingState.loading && (
                <Loader2
                  aria-label={translate("reading.loading")}
                  className="w-3.5 h-3.5 animate-spin text-muted-foreground"
                />
              )}
              <button
                className="inline-flex h-6.5 items-center gap-0.5 px-1.5 rounded-md hover:text-foreground hover:bg-surface-hover disabled:opacity-35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                disabled={readingState.loading || !readingState.canSeek}
                title={translate(
                  readingState.canSeek ? "reading.back" : "reading.noSeek",
                )}
                aria-label={translate("reading.back")}
                onClick={() => speechRef.current?.seek(-5)}
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span className="text-[11px]">5s</span>
              </button>
              <button
                className="inline-flex h-6.5 items-center p-1.5 rounded-md hover:text-foreground hover:bg-surface-hover disabled:opacity-35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                disabled={readingState.loading}
                title={translate(
                  readingState.paused ? "reading.resume" : "reading.pause",
                )}
                aria-label={translate(
                  readingState.paused ? "reading.resume" : "reading.pause",
                )}
                onClick={() => void speechRef.current?.togglePause()}
              >
                {readingState.paused ? (
                  <Play className="w-3.5 h-3.5" />
                ) : (
                  <Pause className="w-3.5 h-3.5" />
                )}
              </button>
              <button
                className="inline-flex h-6.5 items-center gap-0.5 px-1.5 rounded-md hover:text-foreground hover:bg-surface-hover disabled:opacity-35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                disabled={readingState.loading || !readingState.canSeek}
                title={translate(
                  readingState.canSeek ? "reading.forward" : "reading.noSeek",
                )}
                aria-label={translate("reading.forward")}
                onClick={() => speechRef.current?.seek(5)}
              >
                <RotateCw className="w-3.5 h-3.5" />
                <span className="text-[11px]">5s</span>
              </button>
              <button
                className="inline-flex h-6.5 items-center p-1.5 rounded-md hover:text-foreground hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
                title={translate("reading.stop")}
                aria-label={translate("reading.stop")}
                onClick={() => speechRef.current?.stop()}
              >
                <Square className="w-3.5 h-3.5" />
              </button>
              <span
                className="inline-flex"
                title={translate(
                  readingState.canSeek ? "reading.speed" : "reading.noSeek",
                )}
              >
                <Select
                  size="sm"
                  className="h-6.5 w-auto gap-1 rounded-md border-transparent bg-transparent px-1.5 text-[11px] text-inherit hover:border-transparent"
                  aria-label={translate("reading.speed")}
                  disabled={readingState.loading || !readingState.canSeek}
                  value={readingState.speed}
                  onValueChange={(speed) => speechRef.current?.setSpeed(speed)}
                  options={[
                    ...(readingState.speed === 0.5 ? [0.5] : []),
                    1,
                    1.5,
                    2,
                  ].map((speed) => ({ value: speed, label: `×${speed}` }))}
                />
              </span>
            </div>
          )}
          <button
            disabled={chatBusy || changingVersion}
            onClick={() => void handleRegenerate()}
            className="p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-surface-hover transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
            title={translate("message.regenerate")}
            aria-label={translate("message.regenerate")}
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
          {(message.responseVersions?.length ?? 0) > 1 && (
            <div
              className="inline-flex items-center gap-1 tabular-nums text-xs"
              aria-label={translate("message.versions")}
            >
              <button
                aria-label={translate("message.previousVersion")}
                disabled={
                  chatBusy ||
                  changingVersion ||
                  (message.responseVersionIndex ?? 0) === 0
                }
                className="p-1 rounded hover:bg-surface-hover disabled:opacity-35"
                onClick={() =>
                  void selectVersion((message.responseVersionIndex ?? 0) - 1)
                }
              >
                <ChevronLeft className="rtl:rotate-180 h-3.5 w-3.5" />
              </button>
              <span aria-live="polite">
                {(message.responseVersionIndex ?? 0) + 1} /{" "}
                {message.responseVersions!.length}
              </span>
              <button
                aria-label={translate("message.nextVersion")}
                disabled={
                  chatBusy ||
                  changingVersion ||
                  (message.responseVersionIndex ?? 0) >=
                    message.responseVersions!.length - 1
                }
                className="p-1 rounded hover:bg-surface-hover disabled:opacity-35"
                onClick={() =>
                  void selectVersion((message.responseVersionIndex ?? 0) + 1)
                }
              >
                <ChevronRight className="rtl:rotate-180 h-3.5 w-3.5" />
              </button>
            </div>
          )}
          {retryError && (
            <span role="alert" className="text-xs text-danger">
              {translate(retryError)}
            </span>
          )}
          {versionError && (
            <span role="alert" className="text-xs text-danger">
              {translate("message.versionError")}
            </span>
          )}
          {message.modality === "voice" && (
            <span
              className="ms-1 inline-flex items-center select-none text-muted-foreground"
              title={t("voice.message.voiceSent")}
            >
              <Mic className="w-3 h-3" />
            </span>
          )}
          {responseTime && (
            <span className="text-[11px] text-muted-foreground ms-1.5 select-none tabular-nums">
              {responseTime}
            </span>
          )}
        </div>
      )}

      {message.completionStatus === "interrupted" && (
        <div className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-muted/60 px-2 py-1 text-[11px] font-medium text-muted-foreground">
          <XCircle className="h-3 w-3" />
          {t("message.interrupted")}
        </div>
      )}

      {/* Document Viewer Modal (PPTX / PDF / DOCX) */}
      {viewingPptx && (
        <FileViewerModal
          reportId={viewingPptx.reportId}
          filename={viewingPptx.filename}
          downloadUrl={viewingPptx.downloadUrl}
          format={viewingPptx.format}
          artifactVersion={viewingPptx.artifactVersion}
          onClose={() => setViewingPptx(null)}
        />
      )}
    </div>
  );
});
