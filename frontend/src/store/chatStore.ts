import { newId } from "@/lib/insecurePage";
import { chatDrafts } from "../lib/chatDrafts.ts";
import type { PinnedArtifact } from "@/api/artifactsClient";
import { create } from "zustand";
import {
  editTemporaryPrompt,
  selectTemporaryBranch,
  temporaryMessagesForSave,
  type TemporaryMessageTree,
} from "@/lib/temporaryChatBranches";
import {
  editUserMessage as apiEditUserMessage,
  selectUserBranch as apiSelectUserBranch,
  fetchConversations,
  createConversation as apiCreateConversation,
  deleteConversation as apiDeleteConversation,
  updateConversationTitle as apiUpdateConversationTitle,
  updateConversationFlags as apiUpdateConversationFlags,
  fetchConversationMessages,
  importTemporaryConversation,
  fetchConversationDetail,
  fetchModels as apiFetchModels,
  fetchModules as apiFetchModules,
  toggleModule as apiToggleModule,
  type ConversationDTO,
  type MessageDTO,
  type ModuleInfo,
  type ThinkingContext,
} from "@/api/client";
import type { RetrievedSourceDTO } from "@/api/documentsClient";
import { persistedToolCallDetails } from "@/store/toolCallPersistence";
import type { Sandbox } from "@/store/sandboxStore";
import { epochMilliseconds } from "@/lib/timing";
import { isConversationStreaming } from "@/lib/conversationActivity";

// ─── Types ───────────────────────────────────────────────────────

export interface ToolCallResult {
  id: string;
  type:
    | "websearch"
    | "webfetch"
    | "image_search"
    | "vision"
    | "code_exec"
    | "tables"
    | "fields"
    | "skill"
    | "tool_access"
    | "tool_output"
    | "connected"
    | "flashcards"
    | "notes"
    | "quizzes"
    | "artifact"
    | "file_read"
    | "file_write"
    | "deepsearch"
    | "image_gen"
    | "video_gen"
    | "sandbox"
    | "preview";
  status: "running" | "completed" | "warning" | "error";
  title: string;
  agent?: "coder";
  toolName?: string;
  parentId?: string;
  startedAt: number;
  completedAt?: number;
  durationMs?: number;
  // Web search
  query?: string;
  webResults?: { title: string; url: string; snippet: string }[];
  imageScope?: "chat" | "library";
  imageResults?: import("@/api/lensClient").LensMatch[];
  // Code exec
  language?: string;
  code?: string;
  output?: string;
  exitCode?: number;
  // Vision
  imageDescription?: string;
  ocrText?: string;
  // Deep search
  steps?: { label: string; status: "pending" | "running" | "done" }[];
  progress?: { stage: string; completed: number; total: number };
  // Media generation — images (type: "image", data: base64) and reports
  // (type: "report", format, filename, download_url, etc.)
  genResults?: {
    type: string;
    id?: string;
    media_url?: string;
    duration?: number;
    data?: string;
    original_data?: string;
    original_width?: number;
    original_height?: number;
    upscaler?: string;
    filename?: string;
    format?: string;
    download_url?: string;
    thumbnail_url?: string;
    report_id?: string;
    file_path?: string;
    created_at?: number;
    deck_id?: string;
    note_id?: string;
    quiz_id?: string;
    question_count?: number;
    artifact_id?: string;
    version?: number;
    title?: string;
    card_count?: number;
  }[];
  // Files
  filePath?: string;
  fileContent?: string;
  skillName?: string;
  skillResource?: string;
  diff?: string;
  previewUrl?: string;
  previewPort?: number;
  refreshFiles?: boolean;
  sandboxId?: string;
  sandbox?: Sandbox;
  /** The action the user was asked to allow. */
  approval?: import("@/api/approvalsClient").ToolApproval;
  // Error
  error?: string;
  // RAG sources (for rag_search tool calls)
  sources?: RetrievedSourceDTO[];
}

/** A single rendering block in a multi-round assistant message.
 * Blocks are rendered in array order to preserve the chronological flow
 * of the agent turn (thinking → text → tool_call → thinking → ...).
 */
export interface MessageBlock extends ThinkingContext {
  /** Frontend-generated stable ID for React keys. NOT persisted to DB
   * (the DB uses array index as implicit order). */
  id: string;
  type: "thinking" | "text" | "tool_call" | "error";
  // thinking / text / error
  content?: string;
  // thinking only — seconds, null while still thinking
  duration?: number | null;
  // tool_call only
  toolCall?: ToolCallResult;
}

export interface Message {
  parentMessageId?: string | null;
  branchLeafMessageId?: string;
  attachmentSourceMessageId?: string;
  promptVersions?: MessageDTO["promptVersions"];
  responseVersions?: Message[];
  responseVersionIndex?: number;
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  model?: string;
  modality?: "voice" | "text";
  /** Ordered rendering blocks for assistant messages. NULL/undefined for
   * user/system messages. Each block is rendered in order to show the
   * chronological flow of a multi-round agent turn. */
  blocks?: MessageBlock[];
  isStreaming: boolean;
  /** Transient SSE/voice activity; never saved as conversation content. */
  activeActivities?: AgentActivity[];
  createdAt: number;
  completedAt?: number;
  shrugOverlay?: boolean;
  // Image / document info
  hasImage?: boolean;
  hasDocument?: boolean;
  imageCount?: number;
  imageAttachments?: MessageDTO["imageAttachments"];
  localImageFiles?: File[];
  localDocumentFiles?: File[];
  documentCount?: number;
  selectedSourceIds?: string[];
  pinnedArtifact?: PinnedArtifact;
  selectedSourceTitles?: Record<string, string>;
  // Total generation duration across all agent rounds (seconds).
  generationDuration?: number;
  completionStatus?: "streaming" | "completed" | "interrupted" | "error";
  // Deliverable files (reports, etc.) produced by tool calls. Persisted
  // in the DB so download badges survive page refresh.
  deliverables?: Deliverable[];
  // Document digestion progress — populated when the user uploads docs
  // via chat and the backend streams document_digest_* SSE events.
  digestProgress?: DigestProgressItem[];
}

export type AgentActivity =
  "context_compaction" | "conversation_summary" | "memory_extraction";

/**
 * One document digestion progress event for a chat-uploaded document.
 *
 * The backend emits `document_digest_progress`, `document_digest_done`,
 * and `document_digest_error` SSE events while digesting docs uploaded
 * via the chat input. We attach these to the user's message so the UI
 * can show real-time progress inline in the conversation — not just in
 * the right-panel terminal.
 */
export interface DigestProgressItem {
  filename: string;
  stage:
    | "started"
    | "extracting_text"
    | "extracting_images"
    | "chunking"
    | "describing_images"
    | "embedding"
    | "persisting"
    | "done"
    | "error";
  percent: number;
  details: string;
  documentId?: string | null;
  totalChunks?: number;
  totalImages?: number;
  error?: string;
}

/** A deliverable file (report, etc.) produced by a tool call. Persisted
 * in the DB so download badges survive page refresh. */
export interface Deliverable {
  type: string; // "report" | "presentation" | "excel"
  format: string; // "pdf" | "docx" | "pptx" | "xlsx"
  filename: string;
  file_path: string;
  download_url: string;
  thumbnail_url?: string;
  report_id?: string;
  artifact_id?: string;
  version?: number;
  created_at?: number;
}

export interface Conversation {
  temporaryMessageTree?: TemporaryMessageTree;
  id: string;
  isNotebook?: boolean;
  projectId?: string | null;
  temporary?: boolean;
  saving?: boolean;
  title: string;
  messages: Message[];
  model: string;
  sandboxId?: string | null;
  createdAt: number;
  updatedAt: number;
  pinned: boolean;
  archived: boolean;
  pinnedAt: number | null;
  archivedAt: number | null;
}

export interface ModelOption {
  id: string;
  type: string;
  role: string;
  description: string;
  size: string;
}

// ─── Store ───────────────────────────────────────────────────────

interface ChatState {
  conversations: Conversation[];
  activeConversationId: string | null;
  models: ModelOption[];
  selectedModel: string;
  profileName: string;
  profileLabel: string;
  modelsError: string | null;
  isChangingBranch: boolean;
  isLoadingConversations: boolean;
  /** False until the server has answered once: an empty list is only a guess. */
  conversationsLoaded: boolean;
  conversationsError: string | null;
  /** The chat whose last change was undone because it could not be saved. */
  failedChange: { title: string; deleting: boolean } | null;
  dismissFailedChange: () => void;

  // Module state
  modules: ModuleInfo[];
  isLoadingModules: boolean;
  modulesError: string | null;

  // Actions
  loadConversations: () => Promise<void>;
  /** How many conversations the sidebar asks for; "Show more" raises it. */
  conversationLimits: { active: number; archived: number };
  hasMoreConversations: { active: boolean; archived: boolean };
  loadMoreConversations: (list: "active" | "archived") => Promise<void>;
  createConversation: (
    temporary?: boolean,
    projectId?: string,
  ) => Promise<string>;
  saveTemporaryConversation: (id: string) => Promise<void>;
  deleteConversation: (id: string) => Promise<void>;
  setActiveConversation: (id: string | null) => void;
  editUserMessage: (
    conversationId: string,
    messageId: string,
    content: string,
  ) => Promise<string>;
  selectUserBranch: (
    conversationId: string,
    messageId: string,
    targetId: string,
  ) => Promise<void>;
  /** False when the messages could not be read; those shown then stay. */
  loadMessages: (conversationId: string) => Promise<boolean>;
  /** Save a chat started while the server was unreachable. Returns its new id. */
  saveLocalConversation: (id: string) => Promise<string>;
  loadConversationById: (id: string, signal?: AbortSignal) => Promise<boolean>;
  addMessage: (
    conversationId: string,
    message: Omit<Message, "id" | "createdAt" | "isStreaming"> & {
      shrugOverlay?: boolean;
    },
  ) => string;
  updateMessage: (
    conversationId: string,
    messageId: string,
    updates: Partial<Message>,
  ) => void;
  setStreaming: (
    conversationId: string,
    messageId: string,
    streaming: boolean,
  ) => void;
  /** End the unfinished answers of a chat whose connection is lost. */
  failStreamingMessages: (conversationId: string, error: string) => void;
  setAgentActivity: (
    conversationId: string,
    messageId: string,
    activity: AgentActivity,
    active: boolean,
  ) => void;
  renameConversation: (id: string, title: string) => Promise<void>;
  togglePinConversation: (id: string) => Promise<void>;
  toggleArchiveConversation: (id: string) => Promise<void>;
  setConversationTitle: (conversationId: string, title: string) => void;
  /** Loads the model list and hardware profile. Keeps the last ones on failure. */
  loadModels: () => Promise<void>;
  setSelectedModel: (model: string) => void;

  // ── Block-based actions (replace the old toolCalls/thinking actions) ──
  /** Start a new thinking block. Closes any open text block. */
  startThinkingBlock: (
    conversationId: string,
    messageId: string,
    context?: ThinkingContext,
  ) => void;
  /** Append a thinking token to the current thinking block. */
  appendThinkingToken: (
    conversationId: string,
    messageId: string,
    token: string,
  ) => void;
  /** Finalize the current thinking block with a duration. */
  finishThinkingBlock: (
    conversationId: string,
    messageId: string,
    duration: number,
  ) => void;
  /** Append a text token. Opens a new text block if the last block isn't text. */
  appendTextToken: (
    conversationId: string,
    messageId: string,
    token: string,
  ) => void;
  /** Render terminal SSE/transport errors immediately without replacing text. */
  appendErrorBlock: (
    conversationId: string,
    messageId: string,
    error: string,
  ) => void;
  /** Start a new tool_call block with status=running. Returns the block ID
   * (which matches the backend tool call ID for later updates). */
  startToolCallBlock: (
    conversationId: string,
    messageId: string,
    toolCall: ToolCallResult,
  ) => void;
  /** Update a tool_call block by its tool call ID. */
  updateToolCallBlock: (
    conversationId: string,
    messageId: string,
    toolCallId: string,
    updates: Partial<ToolCallResult>,
  ) => void;
  /** Attach RAG sources to a tool_call block by tool call ID. */
  setToolCallSources: (
    conversationId: string,
    messageId: string,
    toolCallId: string,
    sources: RetrievedSourceDTO[],
  ) => void;
  /** Set the total generation duration on the message. */
  setGenerationDuration: (
    conversationId: string,
    messageId: string,
    duration: number,
  ) => void;

  // RAG digestion progress — append a progress item to the user's
  // message when a `document_digest_*` SSE event arrives during chat
  // upload.
  addDigestProgress: (
    conversationId: string,
    messageId: string,
    item: DigestProgressItem,
  ) => void;

  // Deliverables — append deliverable file metadata to a message when
  // a `deliverables` SSE event arrives (report/presentation generated).
  // This makes the download badges show up immediately without refresh.
  addDeliverables: (
    conversationId: string,
    messageId: string,
    deliverables: Deliverable[],
  ) => void;

  // Module actions
  loadModules: () => Promise<void>;
  toggleModule: (moduleName: string, enabled: boolean) => Promise<boolean>;
  setModules: (modules: ModuleInfo[]) => void;

  // Computed
  getActiveConversation: () => Conversation | undefined;
  getActiveMessages: () => Message[];
}

let msgCounter = 0;
const genId = () => `msg-${Date.now()}-${++msgCounter}`;

/** Convert a backend ConversationDTO to the frontend Conversation shape */
function dtoToConversation(dto: ConversationDTO): Conversation {
  return {
    id: dto.id,
    isNotebook: dto.isNotebook ?? false,
    projectId: dto.projectId,
    title: dto.title ?? "New Chat",
    messages: [], // Messages are loaded lazily when a conversation is selected
    model: dto.model ?? "default",
    createdAt: dto.createdAt,
    updatedAt: dto.updatedAt,
    pinned: dto.pinned ?? false,
    archived: dto.archived ?? false,
    pinnedAt: dto.pinnedAt ?? null,
    archivedAt: dto.archivedAt ?? null,
  };
}

/** Convert a backend MessageDTO to the frontend Message shape.
 *
 * The backend stores blocks as a JSONB array; we add frontend-generated
 * IDs for React keys (the DB uses array index as implicit order).
 *
 * Exported so the voice pipeline can convert the `assistant_message`
 * WebSocket event (same DTO message shape) into final Message fields.
 */
/** Repair historical progress snapshots saved as separate blocks with the same ID. */
function coalesceToolCallBlocks(blocks: NonNullable<MessageDTO["blocks"]>) {
  const result: typeof blocks = [];
  const calls = new Map<string, (typeof blocks)[number]>();
  for (const block of blocks) {
    const id = block.type === "tool_call" ? block.tool_call?.id : undefined;
    if (!id) {
      result.push(block);
      continue;
    }
    const existing = calls.get(id);
    if (existing?.tool_call && block.tool_call) {
      const terminal = ["completed", "error", "warning"].includes(
        existing.tool_call.status ?? "",
      );
      if (!(terminal && block.tool_call.status === "running"))
        existing.tool_call = { ...existing.tool_call, ...block.tool_call };
    } else {
      const copy = { ...block, tool_call: { ...block.tool_call } };
      calls.set(id, copy);
      result.push(copy);
    }
  }
  return result;
}

export function dtoToMessage(dto: MessageDTO): Message {
  // Convert backend blocks (raw JSON) to frontend MessageBlock[] with IDs.
  const blocks: MessageBlock[] | undefined = dto.blocks
    ? coalesceToolCallBlocks(dto.blocks).map((b, i) => {
        if (b.type === "tool_call" && b.tool_call) {
          return {
            id: `block-${dto.id}-${i}`,
            type: "tool_call",
            toolCall: {
              id: b.tool_call.id ?? `tc-${dto.id}-${i}`,
              type: (b.tool_call.type as ToolCallResult["type"]) ?? "websearch",
              status:
                (b.tool_call.status as ToolCallResult["status"]) ?? "completed",
              title: b.tool_call.title ?? b.tool_call.type ?? "Tool",
              startedAt: epochMilliseconds(
                b.tool_call.startedAt,
                dto.createdAt,
              ),
              completedAt:
                b.tool_call.completedAt == null
                  ? undefined
                  : epochMilliseconds(b.tool_call.completedAt),
              durationMs: b.tool_call.durationMs,
              progress: b.tool_call.progress,
              query: b.tool_call.query,
              webResults: b.tool_call.webResults,
              genResults: b.tool_call.genResults,
              language: b.tool_call.language,
              code: b.tool_call.code,
              output: b.tool_call.output,
              exitCode: b.tool_call.exitCode,
              ...persistedToolCallDetails(b.tool_call),
              imageDescription: b.tool_call.imageDescription,
              ocrText: b.tool_call.ocrText,
              error: b.tool_call.error,
              sources: b.tool_call.sources,
            },
          };
        }
        return {
          id: `block-${dto.id}-${i}`,
          type: b.type as MessageBlock["type"],
          content: b.content,
          duration: b.duration,
          ...(b.agent === "coder"
            ? {
                agent: b.agent,
                model: b.model,
                round: b.round,
                parentId: b.parentId,
              }
            : {}),
        };
      })
    : undefined;

  return {
    id: dto.id,
    role: dto.role,
    content: dto.content,
    model: dto.model ?? undefined,
    modality: (dto.modality as "voice" | "text" | undefined) ?? undefined,
    blocks,
    isStreaming: dto.completionStatus === "streaming",
    createdAt: dto.createdAt,
    hasImage: dto.hasImage,
    hasDocument: dto.hasDocument,
    imageCount: dto.imageCount,
    imageAttachments: dto.imageAttachments,
    documentCount: dto.documentCount,
    selectedSourceIds: dto.selectedSourceIds,
    pinnedArtifact: dto.pinnedArtifact,
    selectedSourceTitles: dto.selectedSourceTitles,
    promptVersions: dto.promptVersions,
    responseVersions: (dto.completionStatus === "streaming"
      ? dto.responseVersions?.slice(0, -1)
      : dto.responseVersions
    )?.map(dtoToMessage),
    responseVersionIndex: dto.responseVersionIndex,
    generationDuration: dto.generationDuration,
    completionStatus: dto.completionStatus ?? "completed",
    deliverables: (dto.deliverables ?? undefined)?.map((d) => ({
      ...d,
      thumbnail_url:
        d.thumbnail_url ??
        (d.format === "pptx" && d.report_id
          ? `/api/reports/${d.report_id}/thumbnail`
          : undefined),
    })),
  };
}

let conversationLoadVersion = 0;

export const useChatStore = create<ChatState>((set, get) => ({
  conversations: [],
  activeConversationId: null,
  models: [],
  selectedModel: "default",
  profileName: "",
  profileLabel: "",
  modelsError: null,
  isChangingBranch: false,
  isLoadingConversations: false,
  conversationsLoaded: false,
  conversationsError: null,
  failedChange: null,
  dismissFailedChange: () => set({ failedChange: null }),
  modules: [],
  isLoadingModules: false,
  modulesError: null,

  conversationLimits: { active: 50, archived: 100 },
  hasMoreConversations: { active: false, archived: false },

  loadMoreConversations: async (list) => {
    const before = get().conversationLimits;
    set({ conversationLimits: { ...before, [list]: before[list] + 50 } });
    await get().loadConversations();
  },

  loadConversations: async () => {
    const version = ++conversationLoadVersion;
    const limits = get().conversationLimits;
    const temporaryIds = new Set(
      get()
        .conversations.filter((c) => c.temporary)
        .map((c) => c.id),
    );
    set({ isLoadingConversations: true });
    try {
      // Fetch active + archived conversations in parallel (the sidebar
      // shows active ones in the main list and archived ones under a
      // collapsible "Archived" section).
      const [activeDtos, archivedDtos] = await Promise.all([
        fetchConversations(limits.active, 0, false),
        fetchConversations(limits.archived, 0, true),
      ]);
      if (version !== conversationLoadVersion) return;
      const dtos = [...activeDtos, ...archivedDtos];
      const newConvs = dtos.map(dtoToConversation);
      set((s) => ({
        conversations: [
          ...s.conversations.filter(
            (c) =>
              (c.temporary ||
                temporaryIds.has(c.id) ||
                c.id === s.activeConversationId) &&
              !newConvs.some((remote) => remote.id === c.id),
          ),
          ...newConvs.map((newConv) => {
            // Preserve messages from existing conversations in store
            const existing = s.conversations.find((c) => c.id === newConv.id);
            if (existing && existing.messages.length > 0) {
              return existing.saving
                ? existing
                : { ...newConv, messages: existing.messages };
            }
            return newConv;
          }),
        ],
        hasMoreConversations: {
          active: activeDtos.length >= limits.active,
          archived: archivedDtos.length >= limits.archived,
        },
        isLoadingConversations: false,
        conversationsLoaded: true,
        conversationsError: null,
      }));
    } catch (error) {
      if (version === conversationLoadVersion)
        set({
          isLoadingConversations: false,
          conversationsError: (error as Error).message,
        });
    }
  },

  createConversation: async (temporary = false, projectId) => {
    if (!temporary) {
      try {
        const dto = await apiCreateConversation(
          "New Chat",
          get().selectedModel,
          projectId,
        );
        if (dto) {
          const conv = dtoToConversation(dto);
          set((s) => ({
            conversations: [conv, ...s.conversations],
            activeConversationId: conv.id,
          }));
          return conv.id;
        }
      } catch {
        /* fallback below */
      }
    }
    if (projectId) throw new Error("Could not create project chat.");
    const id = temporary ? newId() : `local-${Date.now()}`;
    const now = Date.now();
    const conv: Conversation = {
      id,
      temporary,
      title: "New Chat",
      messages: [],
      model: get().selectedModel,
      createdAt: now,
      updatedAt: now,
      pinned: false,
      archived: false,
      pinnedAt: null,
      archivedAt: null,
    };
    set((s) => ({
      conversations: [conv, ...s.conversations],
      activeConversationId: id,
    }));
    return id;
  },

  saveLocalConversation: async (id) => {
    const dto = await apiCreateConversation("New Chat", get().selectedModel);
    if (!dto) return id;
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === id ? { ...c, id: dto.id } : c,
      ),
      activeConversationId:
        s.activeConversationId === id ? dto.id : s.activeConversationId,
    }));
    return dto.id;
  },

  saveTemporaryConversation: async (id) => {
    const conversation = get().conversations.find((c) => c.id === id);
    if (
      !conversation?.temporary ||
      conversation.saving ||
      get().isChangingBranch ||
      !conversation.messages.length ||
      isConversationStreaming(conversation)
    )
      return;
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === id ? { ...c, saving: true } : c,
      ),
    }));
    try {
      const saved = await importTemporaryConversation({
        id,
        title: conversation.title,
        model: conversation.model,
        active_leaf_client_id:
          conversation.messages[conversation.messages.length - 1]?.id,
        messages: temporaryMessagesForSave(conversation).flatMap((message) => {
          if (message.role === "system") return [];
          const versions = message.responseVersions;
          const latest = versions?.[versions.length - 1] ?? message;
          return [
            {
              client_id: message.id,
              parent_client_id: message.parentMessageId,
              branch_leaf_client_id: message.branchLeafMessageId,
              attachment_source_client_id: message.attachmentSourceMessageId,
              response_versions: versions?.slice(0, -1).map((version) => ({
                ...version,
                model: version.model ?? null,
                tokens: null,
                conversationId: id,
                blocks: version.blocks?.map((block) => ({
                  ...block,
                  tool_call: block.toolCall,
                })),
                responseVersions: undefined,
                responseVersionIndex: undefined,
              })),
              response_version_index: message.responseVersionIndex,
              role: message.role,
              content: latest.content,
              model: latest.model,
              modality: latest.modality,
              has_image: message.hasImage,
              has_document: message.hasDocument,
              image_count: message.imageCount,
              document_count: message.documentCount,
              selected_source_ids: message.selectedSourceIds,
              blocks: latest.blocks?.map((block) => ({
                type: block.type,
                content: block.content,
                duration: block.duration,
                tool_call: block.toolCall ? { ...block.toolCall } : undefined,
              })),
              deliverables: latest.deliverables,
              generation_duration: latest.generationDuration,
              completion_status:
                latest.completionStatus === "streaming"
                  ? "interrupted"
                  : latest.completionStatus,
            },
          ];
        }),
      });
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === id
            ? {
                ...dtoToConversation(saved.conversation),
                messages: saved.messages.map(dtoToMessage),
              }
            : c,
        ),
      }));
    } finally {
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === id && c.saving ? { ...c, saving: false } : c,
        ),
      }));
    }
  },

  deleteConversation: async (id) => {
    const conv = get().conversations.find((c) => c.id === id);
    if (conv?.saving) return;
    // The message box carries the text of an open unsaved chat to a new one.
    const carried =
      id.startsWith("local-") && get().activeConversationId === id;
    // Optimistically remove from local state
    set((s) => ({
      failedChange: null,
      conversations: s.conversations.filter((c) => c.id !== id),
      // Always clear active when deleting the active conversation.
      // The Sidebar's handleDelete will navigate to "/" to match.
      activeConversationId:
        s.activeConversationId === id ? null : s.activeConversationId,
    }));
    // Delete from backend
    if (conv?.temporary) {
      void fetch(`/api/chat/temporary/${id}/discard`, { method: "POST" }).catch(
        () => {},
      );
    } else if (!(await apiDeleteConversation(id)) && conv) {
      // Still on the server: show it again instead of hiding it.
      set((s) => ({
        failedChange: { title: conv.title, deleting: true },
        conversations: s.conversations.some((c) => c.id === id)
          ? s.conversations
          : [...s.conversations, conv],
      }));
      return;
    }
    if (!carried) chatDrafts.delete(id);
  },

  setActiveConversation: (id) => {
    set({ activeConversationId: id });
    // Load messages if not yet loaded
    if (id) {
      const conv = get().conversations.find((c) => c.id === id);
      if (conv && !conv.temporary && conv.messages.length === 0) {
        get().loadMessages(id);
      }
    }
  },

  editUserMessage: async (conversationId, messageId, content) => {
    const state = get();
    const conversation = state.conversations.find(
      (c) => c.id === conversationId,
    );
    if (
      !conversation ||
      isConversationStreaming(conversation) ||
      state.isChangingBranch ||
      conversation.saving
    )
      throw new Error("Chat is unavailable");
    if (conversation.temporary) {
      const id = genId();
      const next = editTemporaryPrompt(
        conversation,
        messageId,
        content,
        id,
        Date.now(),
      );
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === conversationId ? { ...c, ...next } : c,
        ),
      }));
      return id;
    }
    set({ isChangingBranch: true });
    try {
      const index = conversation.messages.findIndex(
        (m) => m.id === messageId && m.role === "user",
      );
      if (index < 0) throw new Error("Message not found");
      const persisted = await fetchConversationMessages(conversationId);
      const original =
        persisted.find((m) => m.id === messageId) ?? persisted[index];
      if (
        !original ||
        original.role !== "user" ||
        original.content !== conversation.messages[index].content
      )
        throw new Error("Conversation changed");
      const dtos = await apiEditUserMessage(
        conversationId,
        original.id,
        content,
      );
      const last = dtos[dtos.length - 1];
      if (!last || last.role !== "user")
        throw new Error("Edited message missing");
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === conversationId
            ? { ...c, messages: dtos.map(dtoToMessage) }
            : c,
        ),
      }));
      return last.id;
    } finally {
      set({ isChangingBranch: false });
    }
  },

  selectUserBranch: async (conversationId, messageId, targetId) => {
    const state = get();
    const conversation = state.conversations.find(
      (c) => c.id === conversationId,
    );
    if (
      !conversation ||
      isConversationStreaming(conversation) ||
      state.isChangingBranch ||
      conversation.saving
    )
      throw new Error("Chat is unavailable");
    if (conversation.temporary) {
      const next = selectTemporaryBranch(conversation, messageId, targetId);
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === conversationId ? { ...c, ...next } : c,
        ),
      }));
      return;
    }
    set({ isChangingBranch: true });
    try {
      const dtos = await apiSelectUserBranch(
        conversationId,
        messageId,
        targetId,
      );
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === conversationId
            ? { ...c, messages: dtos.map(dtoToMessage) }
            : c,
        ),
      }));
    } finally {
      set({ isChangingBranch: false });
    }
  },

  loadMessages: async (conversationId) => {
    if (get().conversations.some((c) => c.id === conversationId && c.temporary))
      return true;
    try {
      const dtos = await fetchConversationMessages(conversationId);
      const messages = dtos.map(dtoToMessage);
      set((s) => ({
        conversations: s.conversations.map((c) =>
          c.id === conversationId ? { ...c, messages } : c,
        ),
      }));
      return true;
    } catch {
      return false;
    }
  },

  /**
   * Load a conversation by ID from the backend (for direct URL access).
   * Returns true if the conversation was found, false if it does not exist.
   * Rejects when that could not be checked.
   */
  loadConversationById: async (id, signal) => {
    const detail = await fetchConversationDetail(id, signal);
    // The user has moved on: do not make this one active.
    signal?.throwIfAborted();
    if (!detail) return false;

    const conv: Conversation = {
      ...dtoToConversation(detail.conversation),
      messages: detail.messages.map(dtoToMessage),
    };

    set((s) => {
      const exists = s.conversations.find((c) => c.id === conv.id);
      if (exists) {
        // Update messages on existing conversation (preserve if already loaded)
        return {
          conversations: s.conversations.map((c) =>
            c.id === conv.id
              ? c.messages.length > 0
                ? c // Keep existing messages if already loaded
                : { ...c, messages: conv.messages }
              : c,
          ),
          activeConversationId: conv.id,
        };
      }
      // Add new conversation to the list
      return {
        conversations: [conv, ...s.conversations],
        activeConversationId: conv.id,
      };
    });
    return true;
  },

  addMessage: (conversationId, message) => {
    const msgId = genId();
    const msg: Message = {
      ...message,
      id: msgId,
      blocks: message.blocks ?? (message.role === "assistant" ? [] : undefined),
      isStreaming: false,
      createdAt: Date.now(),
      shrugOverlay: message.shrugOverlay,
    };
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? { ...c, messages: [...c.messages, msg], updatedAt: Date.now() }
          : c,
      ),
    }));
    return msgId;
  },

  updateMessage: (conversationId, messageId, updates) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) =>
                m.id === messageId ? { ...m, ...updates } : m,
              ),
            }
          : c,
      ),
    }));
  },

  setConversationTitle: (conversationId, title) => {
    const clean = (title ?? "").trim();
    if (!clean) return;
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId ? { ...c, title: clean } : c,
      ),
    }));
  },

  renameConversation: async (id, title) => {
    const clean = (title ?? "").trim();
    if (!clean) return;
    const conv = get().conversations.find((c) => c.id === id);
    if (!conv || conv.saving || conv.title === clean) return;
    // Optimistic local update
    set((s) => ({
      failedChange: null,
      conversations: s.conversations.map((c) =>
        c.id === id ? { ...c, title: clean } : c,
      ),
    }));
    if (conv.temporary) return;
    const ok = await apiUpdateConversationTitle(id, clean);
    if (!ok) {
      // Revert on failure
      set((s) => ({
        failedChange: { title: conv.title, deleting: false },
        conversations: s.conversations.map((c) =>
          c.id === id ? { ...c, title: conv.title } : c,
        ),
      }));
    }
  },

  togglePinConversation: async (id) => {
    const conv = get().conversations.find((c) => c.id === id);
    if (!conv || conv.temporary) return;
    const next = !conv.pinned;
    const prev = {
      pinned: conv.pinned,
      pinnedAt: conv.pinnedAt,
      archived: conv.archived,
      archivedAt: conv.archivedAt,
    };
    // Optimistic local update (pin implies unarchive — mirrors the backend)
    set((s) => ({
      failedChange: null,
      conversations: s.conversations.map((c) =>
        c.id === id
          ? {
              ...c,
              pinned: next,
              pinnedAt: next ? Date.now() : null,
              archived: next ? false : c.archived,
              archivedAt: next ? null : c.archivedAt,
            }
          : c,
      ),
    }));
    const ok = await apiUpdateConversationFlags(id, { pinned: next });
    if (!ok) {
      // Revert on failure
      set((s) => ({
        failedChange: { title: conv.title, deleting: false },
        conversations: s.conversations.map((c) =>
          c.id === id ? { ...c, ...prev } : c,
        ),
      }));
    }
  },

  toggleArchiveConversation: async (id) => {
    const conv = get().conversations.find((c) => c.id === id);
    if (!conv || conv.temporary) return;
    const next = !conv.archived;
    const prev = {
      pinned: conv.pinned,
      pinnedAt: conv.pinnedAt,
      archived: conv.archived,
      archivedAt: conv.archivedAt,
    };
    // Optimistic local update (archive implies unpin — mirrors the backend)
    set((s) => ({
      failedChange: null,
      conversations: s.conversations.map((c) =>
        c.id === id
          ? {
              ...c,
              archived: next,
              archivedAt: next ? Date.now() : null,
              pinned: next ? false : c.pinned,
              pinnedAt: next ? null : c.pinnedAt,
            }
          : c,
      ),
    }));
    const ok = await apiUpdateConversationFlags(id, { archived: next });
    if (!ok) {
      // Revert on failure
      set((s) => ({
        failedChange: { title: conv.title, deleting: false },
        conversations: s.conversations.map((c) =>
          c.id === id ? { ...c, ...prev } : c,
        ),
      }));
    }
  },

  // ── Block-based actions ───────────────────────────────────────────
  // These reconstruct the ordered blocks array from SSE events. Each
  // action finds the message and mutates its blocks array in place.
  // Block IDs are generated as `block-${msgId}-${counter}` so they're
  // stable across re-renders.

  startThinkingBlock: (conversationId, messageId, context) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId) return m;
                const blocks = m.blocks ?? [];
                const blockId = `block-${messageId}-${blocks.length}`;
                return {
                  ...m,
                  blocks: [
                    ...blocks,
                    {
                      id: blockId,
                      type: "thinking" as const,
                      content: "",
                      duration: null,
                      ...context,
                    },
                  ],
                };
              }),
            }
          : c,
      ),
    }));
  },

  appendThinkingToken: (conversationId, messageId, token) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId || !m.blocks?.length) return m;
                const blocks = [...m.blocks];
                const last = blocks[blocks.length - 1];
                if (last.type === "thinking") {
                  blocks[blocks.length - 1] = {
                    ...last,
                    content: (last.content ?? "") + token,
                  };
                }
                return { ...m, blocks };
              }),
            }
          : c,
      ),
    }));
  },

  finishThinkingBlock: (conversationId, messageId, duration) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId || !m.blocks?.length) return m;
                const blocks = [...m.blocks];
                const last = blocks[blocks.length - 1];
                if (last.type === "thinking") {
                  blocks[blocks.length - 1] = { ...last, duration };
                }
                return { ...m, blocks };
              }),
            }
          : c,
      ),
    }));
  },

  appendTextToken: (conversationId, messageId, token) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId) return m;
                const blocks = m.blocks ?? [];
                const last = blocks[blocks.length - 1];
                // If the last block is text, append to it.
                if (last && last.type === "text") {
                  const newBlocks = [...blocks];
                  newBlocks[newBlocks.length - 1] = {
                    ...last,
                    content: (last.content ?? "") + token,
                  };
                  return {
                    ...m,
                    blocks: newBlocks,
                    content: (m.content ?? "") + token,
                  };
                }
                // Otherwise, start a new text block.
                const blockId = `block-${messageId}-${blocks.length}`;
                return {
                  ...m,
                  blocks: [
                    ...blocks,
                    { id: blockId, type: "text" as const, content: token },
                  ],
                  content: (m.content ?? "") + token,
                };
              }),
            }
          : c,
      ),
    }));
  },

  appendErrorBlock: (conversationId, messageId, error) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId) return m;
                const blocks = m.blocks ?? [];
                const duplicate = blocks.some(
                  (block) => block.type === "error" && block.content === error,
                );
                // Legacy messages may have text but no block representation.
                const previous: MessageBlock[] =
                  !blocks.length && m.content
                    ? [
                        {
                          id: `block-${messageId}-text`,
                          type: "text",
                          content: m.content,
                        },
                      ]
                    : blocks;
                return {
                  ...m,
                  completionStatus: "error" as const,
                  blocks: duplicate
                    ? blocks
                    : [
                        ...previous,
                        {
                          id: `block-${messageId}-${previous.length}`,
                          type: "error" as const,
                          content: error,
                        },
                      ],
                };
              }),
            }
          : c,
      ),
    }));
  },

  startToolCallBlock: (conversationId, messageId, toolCall) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId) return m;
                const blocks = m.blocks ?? [];
                // Buffered SSE can replay a start already present in the DB snapshot.
                if (
                  blocks.some(
                    (b) =>
                      b.type === "tool_call" && b.toolCall?.id === toolCall.id,
                  )
                ) {
                  return m;
                }
                const blockId = `block-${messageId}-${blocks.length}`;
                return {
                  ...m,
                  blocks: [
                    ...blocks,
                    {
                      id: blockId,
                      type: "tool_call" as const,
                      toolCall,
                    },
                  ],
                };
              }),
            }
          : c,
      ),
    }));
  },

  updateToolCallBlock: (conversationId, messageId, toolCallId, updates) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId || !m.blocks) return m;
                return {
                  ...m,
                  blocks: m.blocks.map((b) =>
                    b.type === "tool_call" && b.toolCall?.id === toolCallId
                      ? { ...b, toolCall: { ...b.toolCall, ...updates } }
                      : b,
                  ),
                };
              }),
            }
          : c,
      ),
    }));
  },

  setToolCallSources: (conversationId, messageId, toolCallId, sources) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId || !m.blocks) return m;
                return {
                  ...m,
                  blocks: m.blocks.map((b) =>
                    b.type === "tool_call" && b.toolCall?.id === toolCallId
                      ? { ...b, toolCall: { ...b.toolCall, sources } }
                      : b,
                  ),
                };
              }),
            }
          : c,
      ),
    }));
  },

  setGenerationDuration: (conversationId, messageId, duration) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) =>
                m.id === messageId
                  ? {
                      ...m,
                      generationDuration:
                        (m.generationDuration ?? 0) + duration,
                    }
                  : m,
              ),
            }
          : c,
      ),
    }));
  },

  setStreaming: (conversationId, messageId, streaming) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) =>
                m.id === messageId
                  ? {
                      ...m,
                      isStreaming: streaming,
                      ...(streaming
                        ? {}
                        : { completedAt: Date.now(), activeActivities: [] }),
                    }
                  : m,
              ),
            }
          : c,
      ),
    }));
  },

  failStreamingMessages: (conversationId, error) => {
    const conversation = get().conversations.find(
      (c) => c.id === conversationId,
    );
    for (const { id, isStreaming } of conversation?.messages ?? []) {
      if (!isStreaming) continue;
      get().appendErrorBlock(conversationId, id, error);
      get().setStreaming(conversationId, id, false);
    }
  },

  setAgentActivity: (conversationId, messageId, activity, active) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id !== conversationId
          ? c
          : {
              ...c,
              messages: c.messages.map((m) =>
                m.id !== messageId
                  ? m
                  : {
                      ...m,
                      activeActivities: active
                        ? [
                            ...new Set([
                              ...(m.activeActivities ?? []),
                              activity,
                            ]),
                          ]
                        : (m.activeActivities ?? []).filter(
                            (item) => item !== activity,
                          ),
                    },
              ),
            },
      ),
    }));
  },

  loadModels: async () => {
    try {
      const { models, profile, label } = await apiFetchModels();
      set({
        models,
        profileName: profile,
        profileLabel: label,
        modelsError: null,
      });
    } catch (error) {
      set({ modelsError: (error as Error).message });
    }
  },
  setSelectedModel: (model) => set({ selectedModel: model }),

  /**
   * Append a digestion progress event to the user's message. Called
   * from stream.ts when a `document_digest_progress` SSE event arrives.
   * The MessageBubble renders these as an inline progress indicator
   * so the user sees real-time feedback in the conversation itself.
   */
  addDigestProgress: (conversationId, messageId, item) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId) return m;
                // Replace any existing item with the same filename+stage
                // to avoid duplicates, then append the new one.
                const existing = (m.digestProgress ?? []).filter(
                  (p) =>
                    !(
                      p.filename === item.filename &&
                      p.stage === item.stage &&
                      p.percent === item.percent
                    ),
                );
                return {
                  ...m,
                  digestProgress: [...existing, item],
                };
              }),
            }
          : c,
      ),
    }));
  },

  addDeliverables: (conversationId, messageId, deliverables) => {
    set((s) => ({
      conversations: s.conversations.map((c) =>
        c.id === conversationId
          ? {
              ...c,
              messages: c.messages.map((m) => {
                if (m.id !== messageId) return m;
                // Avoid duplicates: only add deliverables whose download_url
                // isn't already in the message's deliverables array.
                const existingUrls = new Set(
                  (m.deliverables ?? []).map((d) => d.download_url),
                );
                const newOnes = deliverables
                  .filter((d) => !existingUrls.has(d.download_url))
                  .map((d) => ({
                    ...d,
                    // Fallback: construct thumbnail_url for PPTX if missing
                    thumbnail_url:
                      d.thumbnail_url ??
                      (d.format === "pptx" && d.report_id
                        ? `/api/reports/${d.report_id}/thumbnail`
                        : undefined),
                  }));
                if (newOnes.length === 0) return m;
                return {
                  ...m,
                  deliverables: [...(m.deliverables ?? []), ...newOnes],
                };
              }),
            }
          : c,
      ),
    }));
  },

  // Module actions
  loadModules: async () => {
    set({ isLoadingModules: true });
    try {
      const modules = await apiFetchModules();
      set({ modules, isLoadingModules: false, modulesError: null });
    } catch (error) {
      set({ isLoadingModules: false, modulesError: (error as Error).message });
    }
  },
  toggleModule: async (moduleName: string, enabled: boolean) => {
    const result = await apiToggleModule(moduleName, enabled);
    if (result) {
      // Update the module in the local state
      set((s) => ({
        modules: s.modules.map((m) =>
          m.name === moduleName
            ? {
                ...m,
                enabled: result.enabled,
                models_downloaded: result.models_downloaded,
              }
            : m,
        ),
      }));
      // Also reload models to include/exclude module models
      await get().loadModels();
      return true;
    }
    return false;
  },
  setModules: (modules) => set({ modules }),

  getActiveConversation: () => {
    const s = get();
    return s.conversations.find((c) => c.id === s.activeConversationId);
  },

  getActiveMessages: () => {
    const conv = get().getActiveConversation();
    return conv?.messages ?? [];
  },
}));
