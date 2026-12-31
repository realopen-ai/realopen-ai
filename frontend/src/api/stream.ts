import type { PinnedArtifact } from "@/api/artifactsClient";
import type { ToolCallResult, AgentActivity } from "@/store/chatStore";
import type { RetrievedSourceDTO } from "@/api/documentsClient";
import { dbgError, createDebugLogger } from "@/lib/debug";
import { persistedToolCallDetails } from "@/store/toolCallPersistence";
import { epochMilliseconds } from "@/lib/timing";
import type { BackendDeliverable, ThinkingContext } from "@/api/client";

const log = createDebugLogger("stream");

export interface StreamCallbacks {
  onAutomationMonitoring?: () => void;
  onToken: (token: string) => void;
  onThinkingStart: (context?: ThinkingContext) => void;
  onThinkingToken: (token: string) => void;
  onThinkingDone: (durationSeconds: number) => void;
  onGenerationDone: (data: {
    thinkingDuration?: number;
    generationDuration: number;
  }) => void;
  onResponseDuration?: (durationSeconds: number) => void;
  onToolCallStart: (toolCall: ToolCallResult) => void;
  onToolCallUpdate: (
    toolCallId: string,
    updates: Partial<ToolCallResult>,
  ) => void;
  onMemoryExtractionStart?: () => void;
  onAgentActivity?: (activity: AgentActivity, active: boolean) => void;
  onMemoryExtractionDone?: (data: {
    count: number;
    ran: boolean;
    pending?: boolean;
  }) => void;
  /** Auto-title — fired when the backend generates an LLM title for the
   * conversation from the first user message (`default_utility` model).
   * The backend persists it; the frontend just updates the store. */
  onConversationTitle?: (title: string) => void;
  /** RAG sources — fired when the agent's rag_search tool retrieves chunks */
  onRagSources?: (sources: RetrievedSourceDTO[], toolCallId: string) => void;
  /** Deliverables — fired when a tool produces a downloadable file (report, presentation) */
  onDeliverables?: (
    deliverables: BackendDeliverable[],
    toolCallId: string,
  ) => void;
  /** Document digestion progress — fired during chat-upload doc digestion */
  onDocumentDigestProgress?: (p: {
    stage: string;
    percent: number;
    details: string;
    filename?: string;
    document_id?: string | null;
    total_chunks?: number;
    total_images?: number;
  }) => void;
  onDocumentDigestDone?: (doc: {
    filename: string;
    document_id: string;
    total_chunks: number;
    total_images: number;
  }) => void;
  onDocumentDigestError?: (info: { filename?: string; error: string }) => void;
  onDone: () => void;
  onInterrupted?: () => void;
  onError: (error: string) => void;
}

/**
 * Idle timeout for SSE streams.
 *
 * If no data is received from the server for this duration, the request is
 * considered dead and aborted. This handles cases where the connection is
 * silently dropped or the backend crashes without sending an error event.
 *
 * Set to 10 minutes.
 */
const STREAM_IDLE_TIMEOUT_MS = 10 * 60 * 1000;

/**
 * `keepalive` lets a message arrive although the page is left at once, but
 * browsers refuse such requests above 64 KiB, all open ones together.
 */
const KEEPALIVE_MAX_BYTES = 32 * 1024;

/** Why the server refused a message, when it says so. */
async function refusal(response: Response): Promise<Error> {
  const body = (await response.json().catch(() => null)) as {
    detail?: unknown;
  } | null;
  return new Error(
    typeof body?.detail === "string" ? body.detail : `HTTP ${response.status}`,
  );
}

/** Open answers by chat: several chats can answer at the same time. */
const activeControllers = new Map<string, Set<AbortController>>();
const temporaryControllers = new Map<string, AbortController>();

function track(
  conversationId: string | undefined,
  controller: AbortController,
) {
  if (!conversationId) return;
  const controllers = activeControllers.get(conversationId) ?? new Set();
  activeControllers.set(conversationId, controllers.add(controller));
}

function untrack(
  conversationId: string | undefined,
  controller: AbortController,
) {
  if (!conversationId) return;
  const controllers = activeControllers.get(conversationId);
  controllers?.delete(controller);
  if (!controllers?.size) activeControllers.delete(conversationId);
}

/** Whether this page is already receiving the answer of a chat. */
export function hasActiveStream(conversationId: string): boolean {
  return (
    activeControllers.has(conversationId) ||
    temporaryControllers.has(conversationId)
  );
}

/** Stop user-visible text generation without treating it as a timeout. */
export async function stopActiveStream(
  conversationId?: string | null,
): Promise<void> {
  if (!conversationId) return;
  const temporary = temporaryControllers.get(conversationId);
  if (temporary) {
    temporary.abort("user_stop");
    return;
  }
  try {
    const response = await fetch(
      `/api/chat/stream/${encodeURIComponent(conversationId)}/stop`,
      { method: "POST", keepalive: true },
    );
    if (response.ok) return;
  } catch {
    // Fall back to closing the local transport below.
  }
  // Only this chat: the others keep answering.
  for (const controller of activeControllers.get(conversationId) ?? [])
    controller.abort("user_stop");
}

/**
 * Stream chat via the JSON endpoint.
 */
export async function streamChat(
  messages: { role: string; content: string }[],
  model: string,
  callbacks: StreamCallbacks,
  options?: {
    conversationId?: string;
    temporary?: boolean;
    userMessageId?: string;
    attachmentSourceMessageId?: string;
    activeMessageIds?: string[];
    modelOverride?: string;
    shrug?: boolean;
    reuseUserMessageId?: string;
    regenerateMessageId?: string;
    resumeCoderTaskId?: string;
    selectedSourceIds?: string[];
    pinnedArtifact?: PinnedArtifact;
  },
): Promise<void> {
  const controller = new AbortController();
  const temporaryId = options?.temporary ? options.conversationId : undefined;
  if (temporaryId) temporaryControllers.set(temporaryId, controller);
  else track(options?.conversationId, controller);
  // An active task may legitimately run for hours. Only dead transports time out.
  // Idle timeout: abort if no data received for this long
  let idleTimeoutId = setTimeout(
    () => controller.abort(),
    STREAM_IDLE_TIMEOUT_MS,
  );

  /** Reset the idle timeout — call every time we receive data from the server */
  const resetIdleTimeout = () => {
    clearTimeout(idleTimeoutId);
    idleTimeoutId = setTimeout(
      () => controller.abort(),
      STREAM_IDLE_TIMEOUT_MS,
    );
  };

  try {
    log(
      `➡️  streamChat START  model=${model}  messages=${messages.length}  convId=${options?.conversationId}`,
    );

    const requestBody = {
      messages,
      model,
      stream: true,
      conversation_id: options?.temporary ? undefined : options?.conversationId,
      temporary_id: temporaryId,
      user_message_id: temporaryId ? options?.userMessageId : undefined,
      attachment_source_message_id: temporaryId
        ? options?.attachmentSourceMessageId
        : undefined,
      active_message_ids: temporaryId ? options?.activeMessageIds : undefined,
      model_override: options?.modelOverride,
      shrug: options?.shrug,
      reuse_user_message_id: options?.reuseUserMessageId,
      regenerate_message_id: options?.regenerateMessageId,
      resume_coder_task_id: options?.resumeCoderTaskId,
      selected_source_ids: options?.selectedSourceIds,
      pinned_artifact: options?.pinnedArtifact,
    };
    log(
      `   request body: messages=${messages.length}  model=${model}  stream=true  convId=${options?.conversationId ?? "none"}  modelOverride=${options?.modelOverride ?? "none"}`,
    );

    const body = JSON.stringify(requestBody);
    const response = await fetch(
      options?.temporary ? "/api/chat/temporary/stream" : "/api/chat/stream",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        signal: controller.signal,
        keepalive:
          !options?.temporary && new Blob([body]).size <= KEEPALIVE_MAX_BYTES,
      },
    );

    // We got a response — reset idle timeout
    resetIdleTimeout();

    log(`   response received  status=${response.status}  ok=${response.ok}`);

    if (!response.ok) {
      dbgError(
        `❌ streamChat response NOT OK  status=${response.status}  statusText=${response.statusText}`,
      );
      throw await refusal(response);
    }

    log("✅ streamChat response OK — starting SSE parse");
    await consumeChatStream(
      response,
      callbacks,
      resetIdleTimeout,
      controller,
      options?.temporary ? undefined : options?.conversationId,
    );
    log("✅ streamChat complete");
  } catch (err) {
    if (controller.signal.reason === "user_stop") {
      callbacks.onInterrupted?.();
      callbacks.onDone();
    } else if (err instanceof DOMException && err.name === "AbortError") {
      callbacks.onError(
        "Request timed out. The AI may be loading - please try again.",
      );
    } else {
      const errorMsg = err instanceof Error ? err.message : "Unknown error";
      dbgError(`❌ streamChat error: ${errorMsg}`);
      callbacks.onError(errorMsg);
    }
  } finally {
    clearTimeout(idleTimeoutId);
    if (!temporaryId) untrack(options?.conversationId, controller);
    if (temporaryId && temporaryControllers.get(temporaryId) === controller) {
      temporaryControllers.delete(temporaryId);
    }
  }
}

/**
 * Stream chat with file uploads (images and documents).
 * Uses the multipart/form-data endpoint.
 */
export async function streamChatWithFiles(
  messages: { role: string; content: string }[],
  model: string,
  callbacks: StreamCallbacks,
  files: {
    images?: File[];
    documents?: File[];
  },
  options?: {
    conversationId?: string;
    temporary?: boolean;
    userMessageId?: string;
    attachmentSourceMessageId?: string;
    activeMessageIds?: string[];
    modelOverride?: string;
    selectedSourceIds?: string[];
    pinnedArtifact?: PinnedArtifact;
  },
): Promise<void> {
  const controller = new AbortController();
  const temporaryId = options?.temporary ? options.conversationId : undefined;
  if (temporaryId) temporaryControllers.set(temporaryId, controller);
  else track(options?.conversationId, controller);
  let idleTimeoutId = setTimeout(
    () => controller.abort(),
    STREAM_IDLE_TIMEOUT_MS,
  );

  const resetIdleTimeout = () => {
    clearTimeout(idleTimeoutId);
    idleTimeoutId = setTimeout(
      () => controller.abort(),
      STREAM_IDLE_TIMEOUT_MS,
    );
  };

  try {
    log(
      `📤 streamChatWithFiles  images=${files.images?.length ?? 0}  docs=${files.documents?.length ?? 0}`,
    );

    const formData = new FormData();
    const text = JSON.stringify(messages);
    formData.append("messages", text);
    const size = [text, ...(files.images ?? []), ...(files.documents ?? [])]
      .map((part) => new Blob([part]).size)
      .reduce((total, bytes) => total + bytes, 0);
    if (model) formData.append("model", model);
    if (temporaryId) {
      formData.append("temporary_id", temporaryId);
      if (options?.userMessageId)
        formData.append("user_message_id", options.userMessageId);
      for (const id of options?.activeMessageIds ?? [])
        formData.append("active_message_ids", id);
    } else if (options?.conversationId)
      formData.append("conversation_id", options.conversationId);
    if (options?.modelOverride)
      formData.append("model_override", options.modelOverride);
    for (const id of options?.selectedSourceIds ?? [])
      formData.append("selected_source_ids", id);
    if (options?.pinnedArtifact)
      formData.append(
        "pinned_artifact",
        JSON.stringify(options.pinnedArtifact),
      );

    // Attach image files
    if (files.images) {
      for (const img of files.images) {
        formData.append("images", img);
      }
    }

    // Attach document files
    if (files.documents) {
      for (const doc of files.documents) {
        formData.append("documents", doc);
      }
    }

    const response = await fetch(
      options?.temporary
        ? "/api/chat/temporary/stream/multipart"
        : "/api/chat/stream/multipart",
      {
        method: "POST",
        body: formData,
        signal: controller.signal,
        keepalive: !options?.temporary && size <= KEEPALIVE_MAX_BYTES,
      },
    );

    resetIdleTimeout();

    log(`   response received  status=${response.status}  ok=${response.ok}`);

    if (!response.ok) {
      dbgError(
        `❌ streamChatWithFiles response NOT OK  status=${response.status}`,
      );
      throw await refusal(response);
    }

    log("✅ streamChatWithFiles response OK — starting SSE parse");
    await consumeChatStream(
      response,
      callbacks,
      resetIdleTimeout,
      controller,
      options?.temporary ? undefined : options?.conversationId,
    );
    log("✅ streamChatWithFiles complete");
  } catch (err) {
    if (controller.signal.reason === "user_stop") {
      callbacks.onInterrupted?.();
      callbacks.onDone();
    } else if (err instanceof DOMException && err.name === "AbortError") {
      callbacks.onError(
        "Request timed out. The AI may be loading - please try again.",
      );
    } else {
      const errorMsg = err instanceof Error ? err.message : "Unknown error";
      dbgError(`❌ streamChatWithFiles error: ${errorMsg}`);
      callbacks.onError(errorMsg);
    }
  } finally {
    clearTimeout(idleTimeoutId);
    if (!temporaryId) untrack(options?.conversationId, controller);
    if (temporaryId && temporaryControllers.get(temporaryId) === controller)
      temporaryControllers.delete(temporaryId);
  }
}

class StreamDisconnected extends Error {}
/** The server could not be reached, as when a phone changes network. */
class ServerUnreachable extends StreamDisconnected {}

const MAX_RECONNECTS = 3;
/** About 25 seconds: the answer continues on the server in the meantime. */
const MAX_UNREACHABLE_RECONNECTS = 8;

function reconnectDelay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", stop);
      reject(new DOMException("Stream interrupted", "AbortError"));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, ms);
    signal.addEventListener("abort", stop, { once: true });
    if (signal.aborted) stop();
  });
}

/** Recover the transport, never resend the user request or recreate UI blocks. */
async function consumeChatStream(
  initial: Response,
  callbacks: StreamCallbacks,
  resetIdleTimeout: () => void,
  controller: AbortController,
  conversationId?: string,
): Promise<void> {
  const checkpoint = Number(initial.headers.get("X-Stream-Cursor") ?? 0);
  const executionId = initial.headers.get("X-Stream-ID");
  const cursor = {
    after: Number.isSafeInteger(checkpoint) && checkpoint >= 0 ? checkpoint : 0,
  };
  let response = initial;
  let reconnect = false;
  let failures = 0;
  let previous = cursor.after;
  while (true) {
    try {
      if (controller.signal.aborted)
        throw new DOMException("Stream interrupted", "AbortError");
      if (reconnect) {
        await reconnectDelay(
          Math.min(250 * 2 ** (failures - 1), 5000),
          controller.signal,
        );
        try {
          response = await fetch(
            `/api/chat/stream/${encodeURIComponent(conversationId!)}/events?after=${cursor.after}`,
            { signal: controller.signal },
          );
        } catch (error) {
          throw new ServerUnreachable(
            error instanceof Error ? error.message : "Connection lost",
          );
        }
        if (!response.ok) {
          const message = `Cannot resume chat stream: HTTP ${response.status}`;
          if (response.status >= 500 || response.status === 429)
            throw new ServerUnreachable(message);
          throw new Error(message);
        }
        if (
          executionId &&
          response.headers.get("X-Stream-ID") !== executionId
        ) {
          throw new Error(
            "The original chat execution is no longer available; refusing to mix responses from another request.",
          );
        }
        resetIdleTimeout();
      }
      await parseSSEStream(response, callbacks, resetIdleTimeout, cursor);
      return;
    } catch (error) {
      if (
        !(error instanceof StreamDisconnected) ||
        !conversationId ||
        controller.signal.aborted
      )
        throw error;
      if (cursor.after > previous) failures = 0;
      previous = cursor.after;
      const limit =
        error instanceof ServerUnreachable
          ? MAX_UNREACHABLE_RECONNECTS
          : MAX_RECONNECTS;
      if (++failures > limit) throw error;
      reconnect = true;
    }
  }
}

/**
 * Generic SSE stream parser that handles the backend's event format.
 *
 * @param resetIdleTimeout - Called every time data is received from the server,
 *   to reset the idle timeout and keep the connection alive as long as the
 *   server is still sending data.
 */
async function parseSSEStream(
  response: Response,
  callbacks: StreamCallbacks,
  resetIdleTimeout: () => void,
  cursor: { after: number },
): Promise<void> {
  const reader = response.body?.getReader();
  if (!reader) throw new Error("No response body");

  const decoder = new TextDecoder();
  let buffer = "";
  let eventCount = 0;
  let eventId: number | undefined;
  try {
    while (true) {
      let next: ReadableStreamReadResult<Uint8Array>;
      try {
        next = await reader.read();
      } catch (error) {
        throw new StreamDisconnected(
          error instanceof Error ? error.message : "Connection lost",
        );
      }
      const { done, value } = next;
      if (done) {
        log(`   SSE reader done signal (after ${eventCount} events)`);
        break;
      }

      // We received data from the server — reset the idle timeout
      resetIdleTimeout();

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        if (line.startsWith("id: ")) {
          const value = Number(line.slice(4));
          eventId =
            Number.isSafeInteger(value) && value > 0 ? value : undefined;
        }
        if (!line.startsWith("data: ")) continue;
        if (eventId !== undefined && eventId <= cursor.after) continue;
        const data = line.slice(6).trim();
        if (data === "[DONE]") {
          log("   SSE [DONE] received");
          callbacks.onDone();
          return;
        }

        let parsed: unknown;
        try {
          parsed = JSON.parse(data);
        } catch {
          continue; /* skip malformed JSON, never swallow callback errors */
        }
        eventCount++;

        // Dispatch the parsed event to the callbacks. Returns true when
        // the event terminates the stream ("done").
        const terminated = dispatchAgentEvent(parsed, callbacks);
        if (eventId !== undefined) cursor.after = eventId;
        eventId = undefined;
        if (terminated) return;
      }
    }
    // EOF is not completion: the connection-independent task can still be running.
    throw new StreamDisconnected("Chat connection closed before completion");
  } finally {
    reader.releaseLock();
  }
}

/** Reattach to a backend-owned agent turn after a page reload. */
const resumeRequests = new Map<string, Promise<boolean>>();

export function resumeChatStream(
  conversationId: string,
  onConnected: () => StreamCallbacks | null | Promise<StreamCallbacks | null>,
): Promise<boolean> {
  const existing = resumeRequests.get(conversationId);
  if (existing) return existing;
  const request = reconnectChatStream(conversationId, onConnected).finally(
    () => {
      resumeRequests.delete(conversationId);
    },
  );
  resumeRequests.set(conversationId, request);
  return request;
}

async function reconnectChatStream(
  conversationId: string,
  onConnected: () => StreamCallbacks | null | Promise<StreamCallbacks | null>,
): Promise<boolean> {
  const controller = new AbortController();
  track(conversationId, controller);
  let idleTimeoutId = setTimeout(
    () => controller.abort(),
    STREAM_IDLE_TIMEOUT_MS,
  );
  const resetIdleTimeout = () => {
    clearTimeout(idleTimeoutId);
    idleTimeoutId = setTimeout(
      () => controller.abort(),
      STREAM_IDLE_TIMEOUT_MS,
    );
  };
  let callbacks: StreamCallbacks | null = null;
  try {
    const response = await fetch(
      `/api/chat/stream/${encodeURIComponent(conversationId)}/events`,
      { signal: controller.signal },
    );
    if (response.status === 404) return false;
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    callbacks = await onConnected();
    if (callbacks === null) {
      await response.body?.cancel();
      return true;
    }
    resetIdleTimeout();
    await consumeChatStream(
      response,
      callbacks,
      resetIdleTimeout,
      controller,
      conversationId,
    );
    return true;
  } catch (error) {
    if (controller.signal.reason === "user_stop") {
      callbacks?.onInterrupted?.();
      callbacks?.onDone();
      return true;
    }
    throw error;
  } finally {
    clearTimeout(idleTimeoutId);
    untrack(conversationId, controller);
  }
}

/**
 * Dispatch ONE parsed agent event to the stream callbacks.
 *
 * This is the single source of truth for the backend agent-event format:
 *   message / thinking_start / thinking / thinking_done /
 *   generation_done / memory_extraction_start / memory_extraction_done /
 *   conversation_title / rag_sources / deliverables /
 *   document_digest_progress / document_digest_done /
 *   document_digest_error / tool_call / done / error.
 *
 * It is used by BOTH transport layers:
 *   • the SSE /api/chat/stream parser above (text chat), and
 *   • the voice WebSocket client, whose `agent_event` frames carry the
 *     exact same event payloads (see voice/useVoiceSession.ts).
 *
 * @returns true if the event terminates the generation ("done").
 */
export function dispatchAgentEvent(
  parsed: unknown,
  callbacks: StreamCallbacks,
): boolean {
  const p = parsed as Record<string, any>;
  const eventType = p.event;
  if (eventType === "automation_monitoring") {
    callbacks.onAutomationMonitoring?.();
  }

  // ── Message token ──
  if (eventType === "message" && p.message?.content) {
    callbacks.onToken(p.message.content);
  }

  // ── Thinking start ──
  if (eventType === "thinking_start") {
    log("   🧠 thinking_start event received");
    callbacks.onThinkingStart(
      p.agent === "coder"
        ? {
            agent: "coder",
            model: p.model,
            round: p.round,
            parentId: p.parentId,
          }
        : undefined,
    );
  }

  // ── Thinking token ──
  if (eventType === "thinking" && p.thinking) {
    callbacks.onThinkingToken(p.thinking);
  }

  // ── Thinking done ──
  if (eventType === "thinking_done") {
    const dur = p.thinkingDuration;
    log(`   🧠 thinking_done event received  duration=${dur}s`);
    if (dur != null) {
      callbacks.onThinkingDone(dur);
    }
  }

  // ── Generation done (metadata for DB persistence) ──
  if (eventType === "generation_done") {
    log(
      `   ⏱️ generation_done event  thinkingDuration=${p.thinkingDuration}  generationDuration=${p.generationDuration}`,
    );
    callbacks.onGenerationDone({
      thinkingDuration: p.thinkingDuration ?? undefined,
      generationDuration: p.generationDuration ?? 0,
    });
  }

  if (eventType === "response_duration" && Number.isFinite(p.duration)) {
    callbacks.onResponseDuration?.(Math.max(0, p.duration));
  }

  // ── Memory extraction start ──
  if (
    eventType === "agent_activity" &&
    ["context_compaction", "conversation_summary"].includes(p.activity) &&
    typeof p.active === "boolean"
  ) {
    callbacks.onAgentActivity?.(p.activity, p.active);
  }

  if (eventType === "memory_extraction_start") {
    log("   🧠 memory_extraction_start event received");
    callbacks.onMemoryExtractionStart?.();
    callbacks.onAgentActivity?.("memory_extraction", true);
  }

  // ── Memory extraction done ──
  if (eventType === "memory_extraction_done") {
    const count = p.count ?? 0;
    const ran = p.ran ?? true;
    const pending = p.pending ?? false;
    log(
      `   🧠 memory_extraction_done event received  count=${count}  ran=${ran}  pending=${pending}`,
    );
    callbacks.onMemoryExtractionDone?.({ count, ran, pending });
    callbacks.onAgentActivity?.("memory_extraction", false);
  }

  // ── Conversation auto-title (LLM-generated from the first message) ──
  if (eventType === "conversation_title" && p.title) {
    log(`   🏷️ conversation_title event received  title=${p.title}`);
    callbacks.onConversationTitle?.(p.title as string);
  }

  // ── RAG sources (agent's rag_search tool returned chunks) ──
  if (eventType === "rag_sources" && p.sources) {
    const sources = p.sources as RetrievedSourceDTO[];
    const tcId = p.tool_call_id as string | undefined;
    log(
      `   🔎 rag_sources event received  sources=${sources.length}  tool_call_id=${tcId ?? "(none)"}`,
    );
    if (callbacks.onRagSources) {
      callbacks.onRagSources(sources, tcId ?? "");
    }
  }

  // ── Deliverables (reports, presentations) ──
  if (eventType === "deliverables" && p.deliverables) {
    const deliverables = p.deliverables as BackendDeliverable[];
    const tcId = p.tool_call_id as string | undefined;
    log(
      `   📦 deliverables event received  count=${deliverables.length}  tool_call_id=${tcId ?? "(none)"}`,
    );
    if (callbacks.onDeliverables) {
      callbacks.onDeliverables(deliverables, tcId ?? "");
    }
  }

  // ── Document digestion progress (chat-upload docs) ──
  if (eventType === "document_digest_progress") {
    log(
      `   📄 document_digest_progress  stage=${p.stage}  percent=${p.percent}  file=${p.filename}`,
    );
    callbacks.onDocumentDigestProgress?.({
      stage: p.stage,
      percent: p.percent,
      details: p.details,
      filename: p.filename,
      document_id: p.document_id,
      total_chunks: p.total_chunks,
      total_images: p.total_images,
    });
  }

  if (eventType === "document_digest_done") {
    log(
      `   📄✅ document_digest_done  file=${p.filename}  chunks=${p.total_chunks}`,
    );
    callbacks.onDocumentDigestDone?.({
      filename: p.filename,
      document_id: p.document_id,
      total_chunks: p.total_chunks,
      total_images: p.total_images,
    });
  }

  if (eventType === "document_digest_error") {
    log(`   📄❌ document_digest_error  file=${p.filename}  error=${p.error}`);
    callbacks.onDocumentDigestError?.({
      filename: p.filename,
      error: p.error,
    });
  }

  // ── Tool call event ──
  if (eventType === "tool_call" && p.tool_call) {
    const tc = p.tool_call;
    const tcId = tc.id ?? `tc-${Date.now()}`;

    // Progress-only events update the existing block, never start a second one.
    if (tc.progress && tc.id) {
      callbacks.onToolCallUpdate(tcId, { progress: tc.progress });
    }
    // The answer to a question arrives for a call that is already shown.
    if (tc.approval && tc.id && tc.status === "running") {
      callbacks.onToolCallUpdate(tcId, {
        approval: tc.approval,
        startedAt: epochMilliseconds(tc.startedAt),
      });
    }
    if (tc.refreshFiles === true && tc.id && !tc.status) {
      callbacks.onToolCallUpdate(tcId, {
        refreshFiles: true,
        sandboxId: tc.sandboxId,
      });
    }

    if (tc.status === "running") {
      log(`   🔧 tool_call running: type=${tc.type} title=${tc.title}`);
      // Build the full ToolCallResult and start a new tool_call block.
      // The backend-provided ID is used directly (no frontend remapping)
      // so subsequent updates and rag_sources events can match by ID.
      callbacks.onToolCallStart({
        id: tcId,
        type: tc.type,
        status: "running",
        title: tc.title ?? tc.type,
        startedAt: epochMilliseconds(tc.startedAt),
        progress: tc.progress,
        query: tc.query,
        language: tc.language,
        code: tc.code,
        imageDescription: tc.imageDescription,
        ocrText: tc.ocrText,
        webResults: tc.webResults,
        genResults: tc.genResults,
        output: tc.output,
        exitCode: tc.exitCode,
        ...persistedToolCallDetails(tc),
      });
      // If the backend already sent results in the start event, mark as completed
      if (tc.webResults && tc.webResults.length > 0) {
        callbacks.onToolCallUpdate(tcId, {
          status: "completed",
          completedAt: Date.now(),
          webResults: tc.webResults,
        });
      }
      // Similarly for genResults
      if (tc.genResults && tc.genResults.length > 0) {
        callbacks.onToolCallUpdate(tcId, {
          status: "completed",
          completedAt: Date.now(),
          genResults: tc.genResults,
        });
      }
    } else if (
      tc.status === "completed" ||
      tc.status === "error" ||
      tc.status === "warning"
    ) {
      log(`   🔧 tool_call ${tc.status}: type=${tc.type}`);

      // Validation can reject a call before execution starts. Register its
      // terminal event too; the store deduplicates IDs already present from
      // a running event or a persisted/replayed snapshot.
      if (tc.type) {
        callbacks.onToolCallStart({
          ...tc,
          id: tcId,
          title: tc.title ?? tc.type,
          startedAt: epochMilliseconds(tc.startedAt),
          completedAt:
            tc.completedAt == null
              ? undefined
              : epochMilliseconds(tc.completedAt),
          ...persistedToolCallDetails(tc),
        });
      }

      const updates: Partial<ToolCallResult> = {
        status: tc.status,
      };
      if (tc.completedAt != null) {
        updates.completedAt = epochMilliseconds(tc.completedAt);
      }
      if (tc.durationMs != null) {
        updates.durationMs = tc.durationMs;
      }
      if (tc.webResults) updates.webResults = tc.webResults;
      if (tc.query) updates.query = tc.query;
      if (tc.genResults) updates.genResults = tc.genResults;
      if (tc.output) updates.output = tc.output;
      if (tc.exitCode !== undefined) updates.exitCode = tc.exitCode;
      if (tc.refreshFiles === true) updates.refreshFiles = true;
      if (tc.imageDescription) updates.imageDescription = tc.imageDescription;
      if (tc.ocrText) updates.ocrText = tc.ocrText;
      Object.assign(updates, persistedToolCallDetails(tc));
      if (tc.error) updates.error = tc.error;

      callbacks.onToolCallUpdate(tcId, updates);
    }
  }

  // ── Done event ──
  if (eventType === "done") {
    // Agent-loop done precedes persistence, response-duration, title, and
    // other terminal events. Only the transport-level [DONE] finalizes UI.
    log("   agent loop done; awaiting transport completion");
  }

  if (eventType === "interrupted") {
    callbacks.onInterrupted?.();
  }

  // ── Error event ──
  if (eventType === "error" && p.error) {
    dbgError(`   ❌ error event: ${p.error}`);
    callbacks.onError(
      typeof p.error === "string"
        ? p.error
        : (p.error.message ?? "Unknown error"),
    );
  }

  return false;
}

// ─── Demo Mode ──────────────────────────────────────────────────
// Fallback for when the backend is unreachable.
// Generates mock streaming responses with tool calls.

export async function streamChatDemo(
  userMessage: string,
  callbacks: StreamCallbacks,
): Promise<void> {
  log(`🎭 streamChatDemo  message=${userMessage.slice(0, 80)}`);

  const lowerMsg = userMessage.toLowerCase();

  const hasSearch =
    lowerMsg.includes("search") ||
    lowerMsg.includes("find") ||
    lowerMsg.includes("look up") ||
    lowerMsg.includes("what is") ||
    lowerMsg.includes("who is") ||
    lowerMsg.includes("latest");
  const hasCode =
    lowerMsg.includes("code") ||
    lowerMsg.includes("python") ||
    lowerMsg.includes("script") ||
    lowerMsg.includes("calculate") ||
    lowerMsg.includes("run") ||
    lowerMsg.includes("write a");

  const delay = (ms: number) => new Promise((r) => setTimeout(r, ms));

  // Demo: simulate thinking
  callbacks.onThinkingStart();
  const thinkWords = "Let me analyze this question carefully...".split(" ");
  for (let i = 0; i < thinkWords.length; i++) {
    callbacks.onThinkingToken(i === 0 ? thinkWords[i] : " " + thinkWords[i]);
    await delay(40);
  }
  callbacks.onThinkingDone(2);

  if (hasSearch) {
    const tcId = `demo-tc-search-${Date.now()}`;
    callbacks.onToolCallStart({
      id: tcId,
      type: "websearch",
      status: "running",
      title: "Searching the web",
      startedAt: Date.now(),
      query: userMessage,
    });
    await delay(1200);
    callbacks.onToolCallUpdate(tcId, {
      status: "completed",
      completedAt: Date.now(),
      webResults: [
        {
          title: "Wikipedia - Related Topic",
          url: "https://en.wikipedia.org/wiki/Example",
          snippet:
            "Comprehensive overview of the topic with historical context and current developments...",
        },
        {
          title: "Recent Research Paper (2025)",
          url: "https://arxiv.org/abs/example",
          snippet:
            "Novel approach demonstrating significant improvements in accuracy and efficiency...",
        },
        {
          title: "Technical Documentation",
          url: "https://docs.example.com/guide",
          snippet:
            "Official documentation covering installation, configuration, and best practices...",
        },
      ],
    });
  }

  if (hasCode) {
    const codeSnippet = `import numpy as np\n\ndata = np.random.randn(1000)\nmean = np.mean(data)\nstd = np.std(data)\nprint(f"Mean: {mean:.4f}")\nprint(f"Std:  {std:.4f}")`;

    const tcId = `demo-tc-code-${Date.now()}`;
    callbacks.onToolCallStart({
      id: tcId,
      type: "code_exec",
      status: "running",
      title: "Running code",
      startedAt: Date.now(),
      language: "python",
      code: codeSnippet,
    });
    await delay(1500);
    callbacks.onToolCallUpdate(tcId, {
      status: "completed",
      completedAt: Date.now(),
      output: `Mean: 0.0234\nStd:  1.0012\n\nProcess exited with code 0`,
      exitCode: 0,
    });
  }

  const responses: Record<string, string> = {
    default:
      "I'd be happy to help you with that! Let me think about your question and provide a comprehensive answer.\n\nBased on my analysis, here are the key points to consider:\n\n1. **Context matters** — The approach you take should depend on your specific requirements and constraints.\n\n2. **Best practices** — Following established patterns and conventions will help ensure maintainability and reliability.\n\n3. **Testing** — Always verify your assumptions with real-world testing and validation.\n\nWould you like me to elaborate on any of these points?",
    search:
      "I searched the web for you and found several relevant results. Here's a summary of what I found:\n\nThe most up-to-date information suggests that this topic has seen significant developments recently. Key findings include:\n\n- **Recent advances** have improved performance by approximately 30%\n- **New methodologies** are being adopted across the industry\n- **Community consensus** is forming around best practices\n\nCheck the search results in the sandbox panel for more details.",
    code: "I've written and executed the code for you. Here's what happened:\n\nThe code ran successfully and produced the expected output. You can see the full execution details in the sandbox panel.\n\n**Key observations:**\n- The calculation completed without errors\n- Results are statistically significant\n- The approach scales well with larger datasets\n\nWould you like me to modify the code or run additional analysis?",
  };

  let responseKey = "default";
  if (hasSearch && hasCode) responseKey = "search";
  else if (hasSearch) responseKey = "search";
  else if (hasCode) responseKey = "code";

  const response = responses[responseKey];
  const words = response.split(" ");

  for (let i = 0; i < words.length; i++) {
    callbacks.onToken(i === 0 ? words[i] : " " + words[i]);
    await delay(30 + Math.random() * 40);
  }

  log("🎭 streamChatDemo complete");
  callbacks.onGenerationDone({ thinkingDuration: 2, generationDuration: 5 });
  callbacks.onDone();
}
