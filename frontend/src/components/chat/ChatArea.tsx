import { errorText } from "@/lib/errorText";
import { ProjectChatControls } from "@/components/projects/ProjectChatControls";
import { regenerationHistory } from "@/lib/chatRegeneration";
import type { ArtifactChatDraft, PinnedArtifact } from "@/api/artifactsClient";
import { useRef, useEffect, useCallback, useState } from "react";
import { useLocation, useParams, useNavigate } from "react-router-dom";
import { MobileMenuButton } from "@/components/layout/Sidebar";
import { MessageBubble } from "@/components/chat/MessageBubble";
import { ErrorBoundary } from "@/components/ui/ErrorBoundary";
import { CoderTaskPanel } from "@/components/chat/CoderTaskPanel";
import { InputArea, parseSlashCommand } from "@/components/chat/InputArea";
import { VoiceCallPanel } from "@/components/chat/VoiceCallPanel";
import { WelcomeScreen } from "@/components/chat/WelcomeScreen";
import { useChatStore, type ToolCallResult } from "@/store/chatStore";
import { useUIStore } from "@/store/uiStore";
import { useSandboxStore } from "@/store/sandboxStore";
import { useMemoryStore } from "@/store/memoryStore";
import { useT } from "@/store/settingsStore";
import {
  Brain,
  Check,
  ChevronDown,
  Clock,
  Loader2,
  Mic,
  Save,
} from "lucide-react";
import {
  streamChat,
  streamChatWithFiles,
  streamChatDemo,
  resumeChatStream,
  hasActiveStream,
  stopActiveStream,
  type StreamCallbacks,
} from "@/api/stream";
import {
  isChatStreaming,
  isConversationStreaming,
} from "@/lib/conversationActivity";
import type { RetrievedSourceDTO } from "@/api/documentsClient";
import { Button } from "@/components/ui/button";
import { LoadError } from "@/components/ui/LoadError";
import { ScrollArea } from "@/components/ui/scroll-area";
import { createDebugLogger } from "@/lib/debug";
import {
  useVoiceSession,
  type BuildStreamCallbacksOptions,
} from "@/voice/useVoiceSession";
import { useVoiceStore, INTERRUPT_FLASH_MS } from "@/voice/voiceStore";
import { responseTransportForStop } from "@/voice/responseControl";
import { cn } from "@/lib/utils";
import {
  completionPreview,
  closeApprovalNotification,
  notifyApprovalWaiting,
  notifyResponseCompleted,
} from "@/lib/responseNotifications";
import {
  formatCodeExecOutput,
  generalCodeExecCommand,
} from "@/lib/codeExecOutput";

const log = createDebugLogger("ChatArea");

const DEMO_MODE = false; // Set to true to enable demo mode with fake streaming responses (for testing without backend)

export function ChatArea({
  notebookConversationId,
  notebookMode = false,
  drawMessages = true,
}: {
  notebookConversationId?: string;
  notebookMode?: boolean;
  /** Off for the copy the screen size hides: it keeps running, undrawn. */
  drawMessages?: boolean;
}) {
  const { conversationId: routeConvId } = useParams<{
    conversationId: string;
  }>();
  const urlConvId = notebookMode ? notebookConversationId : routeConvId;
  const chatRoot = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const setRightPanelOpen = useUIStore((s) => s.setRightPanelOpen);
  const setRightPanelTab = useUIStore((s) => s.setRightPanelTab);
  const addTerminalLine = useSandboxStore((s) => s.addTerminalLine);
  const selectPreview = useSandboxStore((s) => s.selectPreview);
  const isExtracting = useMemoryStore((s) => s.isExtracting);
  const lastExtraction = useMemoryStore((s) => s.lastExtraction);
  const t = useT();

  // Keep a newly-created ID available during the route transition. The URL is
  // updated immediately so a reload can reconnect to long-running work.
  const [pendingConvId, setPendingConvId] = useState<string | null>(null);

  // Loading state for when fetching a conversation from the backend by URL
  const [isLoadingConv, setIsLoadingConv] = useState(false);
  const [convError, setConvError] = useState<string | null>(null);
  const [convAttempt, setConvAttempt] = useState(0);
  const [hydratedConvId, setHydratedConvId] = useState<string | null>(null);

  // Stream generation counter — prevents stale onDone/onError callbacks
  // from redirecting the user after they've navigated away.
  const streamGenerationRef = useRef(0);

  // The effective conversation ID: URL param takes priority, then pending
  const effectiveConvId = urlConvId ?? pendingConvId ?? null;

  const conv = useChatStore((s) =>
    effectiveConvId
      ? s.conversations.find((c) => c.id === effectiveConvId)
      : undefined,
  );
  const messages = conv?.messages ?? [];
  const isStreaming = !!conv && isConversationStreaming(conv);
  useEffect(() => {
    function discardTemporaryChats(event: PageTransitionEvent) {
      if (event.persisted) return;
      for (const chat of useChatStore.getState().conversations) {
        if (chat.temporary && !chat.saving) {
          navigator.sendBeacon(`/api/chat/temporary/${chat.id}/discard`);
        }
      }
    }
    window.addEventListener("pagehide", discardTemporaryChats);
    return () => window.removeEventListener("pagehide", discardTemporaryChats);
  }, []);
  const [temporaryMode, setTemporaryMode] = useState(false);
  const location = useLocation();
  const artifactDraft = (
    location.state as { artifactChatDraft?: ArtifactChatDraft } | null
  )?.artifactChatDraft;
  useEffect(() => {
    if (artifactDraft) setTemporaryMode(false);
  }, [artifactDraft]);
  const [saveErrorId, setSaveErrorId] = useState<string | null>(null);
  const home = !notebookMode && !effectiveConvId;
  const temporary = conv?.temporary === true || (home && temporaryMode);
  const saveTemporaryConversation = useChatStore(
    (s) => s.saveTemporaryConversation,
  );

  async function saveTemporary() {
    if (!conv) return;
    setSaveErrorId(null);
    try {
      await saveTemporaryConversation(conv.id);
    } catch {
      setSaveErrorId(conv.id);
    }
  }

  // ── Voice session state (reactive, for indicators) ──
  const voiceState = useVoiceStore((s) => s.voiceState);
  const partialTranscript = useVoiceStore((s) => s.partialTranscript);
  const interruptFlashAt = useVoiceStore((s) => s.interruptFlashAt);
  const [flashActive, setFlashActive] = useState(false);
  useEffect(() => {
    if (interruptFlashAt == null) {
      setFlashActive(false);
      return;
    }
    setFlashActive(true);
    const timer = setTimeout(
      () => setFlashActive(false),
      Math.max(0, INTERRUPT_FLASH_MS - (Date.now() - interruptFlashAt)),
    );
    return () => clearTimeout(timer);
  }, [interruptFlashAt]);

  // ── Sync URL conversation ID with store on mount / URL change ──
  useEffect(() => {
    if (!urlConvId) {
      // On home page — clear active conversation (unless there's a pending one)
      if (!pendingConvId) {
        useChatStore.getState().setActiveConversation(null);
      }
      setHydratedConvId(null);
      return;
    }

    // Check if conversation exists in the store
    const existsInStore = useChatStore
      .getState()
      .conversations.find((c) => c.id === urlConvId);

    if (existsInStore?.temporary || existsInStore?.messages.length) {
      // Already in store — just set as active and load messages if needed
      useChatStore.getState().setActiveConversation(urlConvId);
      setHydratedConvId(urlConvId);
      return;
    }

    // Just saved under its real ID: the address is about to follow.
    if (pendingConvId && urlConvId.startsWith("local-")) return;

    // Not in store — try to load from backend
    const controller = new AbortController();
    setIsLoadingConv(true);
    useChatStore
      .getState()
      .loadConversationById(urlConvId, controller.signal)
      .then((found) => {
        if (controller.signal.aborted) return;
        setIsLoadingConv(false);
        if (!found) {
          log("Conversation %s not found, redirecting to home", urlConvId);
          navigate("/", { replace: true });
        } else {
          setHydratedConvId(urlConvId);
        }
      })
      .catch((error: Error) => {
        if (controller.signal.aborted) return;
        setIsLoadingConv(false);
        setConvError(errorText(error));
      });
    return () => {
      controller.abort();
      setIsLoadingConv(false);
      setConvError(null);
    };
  }, [urlConvId, pendingConvId, navigate, convAttempt]);

  // ── Clear pending state when URL catches up ──
  useEffect(() => {
    if (urlConvId && pendingConvId && urlConvId === pendingConvId) {
      // URL now matches the pending conversation — clean up
      setPendingConvId(null);
      useChatStore.getState().setActiveConversation(urlConvId);
    }
  }, [urlConvId, pendingConvId]);

  // ── Increment stream generation when navigating away ──
  useEffect(() => {
    // When the URL changes, increment the stream generation so that
    // any stale onDone/onError callbacks don't redirect the user
    streamGenerationRef.current += 1;
  }, [urlConvId]);

  // ── Scroll to bottom on new messages ──
  // Not while the user reads further up: they come back by scrolling down,
  // with the button, by sending a message or by opening another conversation.
  const followRef = useRef(true);
  const scrollRootRef = useRef<HTMLDivElement>(null);
  // Only the list: scrollIntoView also moved the page, and cut off the header on phones.
  const scrollToEnd = useCallback((behavior?: ScrollBehavior | "follow") => {
    const list = scrollRootRef.current?.querySelector(
      "[data-radix-scroll-area-viewport]",
    );
    if (!list) return;
    // A fast answer outruns the animation: catch up at once when far behind.
    const far =
      list.scrollHeight - list.scrollTop - list.clientHeight >
      list.clientHeight / 2;
    list.scrollTo({
      top: list.scrollHeight,
      behavior: behavior !== "follow" ? behavior : far ? "auto" : "smooth",
    });
  }, []);
  const userMessageCount = messages.filter((m) => m.role === "user").length;
  useEffect(() => {
    followRef.current = true;
  }, [effectiveConvId, userMessageCount]);

  const followTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  useEffect(() => {
    // One at a time: starting over with every word would never scroll.
    if (!followRef.current || followTimer.current !== undefined) return;
    // wait 100ms to allow the new message to render before scrolling
    followTimer.current = setTimeout(() => {
      followTimer.current = undefined;
      if (followRef.current) scrollToEnd("follow");
    }, 100);
  }, [messages]);
  useEffect(
    () => () => {
      clearTimeout(followTimer.current);
      followTimer.current = undefined;
    },
    [],
  );

  // A copy that was hidden until now opens on the latest message.
  useEffect(() => {
    if (drawMessages) scrollToEnd();
  }, [drawMessages]);

  // ── Floating "scroll to bottom" button ──
  // Appears only when the user has scrolled away from the bottom of the
  // conversation. Listens on the Radix ScrollArea viewport element.
  const [showScrollButton, setShowScrollButton] = useState(false);
  const showMessagesArea =
    !isLoadingConv && (messages.length > 0 || effectiveConvId != null);

  useEffect(() => {
    if (!showMessagesArea) {
      setShowScrollButton(false);
      return;
    }
    const root = scrollRootRef.current;
    if (!root) return;
    const viewport = root.querySelector<HTMLElement>(
      "[data-radix-scroll-area-viewport]",
    );
    if (!viewport) return;
    let lastTop = viewport.scrollTop;
    const onScroll = () => {
      const distanceFromBottom =
        viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight;
      if (viewport.scrollTop < lastTop && distanceFromBottom > 4)
        followRef.current = false;
      else if (viewport.scrollTop > lastTop && distanceFromBottom < 40)
        followRef.current = true;
      lastTop = viewport.scrollTop;
      setShowScrollButton(distanceFromBottom > 320);
    };
    onScroll();
    viewport.addEventListener("scroll", onScroll, { passive: true });
    return () => viewport.removeEventListener("scroll", onScroll);
  }, [showMessagesArea, effectiveConvId]);

  const scrollToBottom = useCallback(() => {
    followRef.current = true;
    scrollToEnd("smooth");
  }, []);

  // ── Shared stream callbacks (used by BOTH text chat and voice) ──
  // Extracted from handleSend so the voice pipeline (useVoiceSession) can
  // drive the EXACT same store updates — voice responses render identically
  // to text responses (thinking blocks, text tokens, tool_call blocks,
  // rag sources, deliverables, generation duration, navigation).
  const buildStreamCallbacks = useCallback(
    (
      convId: string,
      assistantMsgId: string,
      opts: BuildStreamCallbacksOptions,
    ): StreamCallbacks => {
      const { userMsgId, isFromHomePage, origin } = opts;

      // Capture values for the closure — these won't change after this point
      const capturedConvId = convId;
      const capturedIsFromHomePage = isFromHomePage;
      let automationMonitoring = false;
      const capturedGeneration = ++streamGenerationRef.current;
      const terminalToolIds = new Set<string>();
      const streamedToolTypes = new Map<string, ToolCallResult["type"]>();
      const streamedToolCalls = new Map<
        string,
        Pick<ToolCallResult, "agent" | "toolName" | "title" | "exitCode">
      >();
      let thinkingStartedAt: number | null = null;

      // Tool call → its open question, shown as a notification elsewhere.
      const waitingApprovals = new Map<string, string>();
      const closeWaitingApproval = (toolCallId: string) => {
        const approvalId = waitingApprovals.get(toolCallId);
        waitingApprovals.delete(toolCallId);
        if (approvalId) closeApprovalNotification(approvalId);
      };
      const closeWaitingApprovals = () =>
        [...waitingApprovals.keys()].forEach(closeWaitingApproval);
      const finishInterruptedThinking = () => {
        closeWaitingApprovals();
        if (thinkingStartedAt === null) return;
        const duration = Math.max(
          1,
          Math.round((Date.now() - thinkingStartedAt) / 1000),
        );
        useChatStore
          .getState()
          .finishThinkingBlock(capturedConvId, assistantMsgId, duration);
        thinkingStartedAt = null;
      };

      return {
        onAutomationMonitoring: () => {
          automationMonitoring = true;
        },
        onToken: (token: string) =>
          useChatStore
            .getState()
            .appendTextToken(capturedConvId, assistantMsgId, token),
        onThinkingStart: (context) => {
          thinkingStartedAt = Date.now();
          useChatStore
            .getState()
            .startThinkingBlock(capturedConvId, assistantMsgId, context);
        },
        onThinkingToken: (token: string) => {
          useChatStore
            .getState()
            .appendThinkingToken(capturedConvId, assistantMsgId, token);
        },
        onThinkingDone: (durationSeconds: number) => {
          useChatStore
            .getState()
            .finishThinkingBlock(
              capturedConvId,
              assistantMsgId,
              durationSeconds,
            );
          thinkingStartedAt = null;
        },
        onGenerationDone: (data: {
          thinkingDuration?: number;
          generationDuration: number;
        }) => {
          const s = useChatStore.getState();
          s.setGenerationDuration(
            capturedConvId,
            assistantMsgId,
            data.generationDuration,
          );
          // `generation_done` closes one model round, not the whole agent
          // turn. Tool execution may now begin and further rounds may
          // follow, so streaming remains active until `done` / [DONE].
        },
        onResponseDuration: (durationSeconds: number) => {
          useChatStore
            .getState()
            .updateMessage(capturedConvId, assistantMsgId, {
              generationDuration: durationSeconds,
            });
        },
        onMemoryExtractionStart: () => {
          useMemoryStore.getState().setExtracting(true);
        },
        onAgentActivity: (activity, active) => {
          useChatStore
            .getState()
            .setAgentActivity(capturedConvId, assistantMsgId, activity, active);
        },
        // Auto-title — the backend generated an LLM title from the first
        // user message (default_utility model) and already persisted it;
        // update the sidebar live. Replaces the optimistic preview above.
        onConversationTitle: (title: string) => {
          useChatStore.getState().setConversationTitle(capturedConvId, title);
        },
        onMemoryExtractionDone: ({
          count,
          ran,
          pending,
        }: {
          count: number;
          ran: boolean;
          pending?: boolean;
        }) => {
          const ms = useMemoryStore.getState();
          ms.setExtracting(false);
          if (ran && count > 0) {
            ms.setLastExtraction(count);
            // Refresh the Brain page memory list so newly-extracted
            // memories appear if the user navigates there.
            ms.loadMemories();
            ms.loadCategories();
          } else if (ran && pending) {
            // Extraction was enqueued to the background queue (KV-cache
            // protection). The actual count isn't available yet — refresh
            // the memories list after a short delay so the user sees the
            // new memories once the background job completes.
            ms.clearLastExtraction();
            setTimeout(() => {
              ms.loadMemories();
              ms.loadCategories();
            }, 5000);
          } else {
            ms.clearLastExtraction();
          }
        },
        // RAG sources — attach to the tool_call block by tool call ID.
        onRagSources: (sources: RetrievedSourceDTO[], toolCallId: string) => {
          useChatStore
            .getState()
            .setToolCallSources(
              capturedConvId,
              assistantMsgId,
              toolCallId,
              sources,
            );
        },
        // Deliverables — add to the message's deliverables array so the
        // download badges show up immediately (without page refresh).
        onDeliverables: (deliverables) => {
          useChatStore
            .getState()
            .addDeliverables(capturedConvId, assistantMsgId, deliverables);
        },
        // Document digestion progress — emitted while chat-uploaded
        // documents are being extracted/chunked/embedded. Surface it
        // BOTH in the right panel terminal AND inline on the user's
        // message bubble so the user sees real-time progress in the
        // conversation itself (not just in a side panel).
        onDocumentDigestProgress: (p: {
          stage: string;
          percent: number;
          details: string;
          filename?: string;
          document_id?: string | null;
          total_chunks?: number;
          total_images?: number;
        }) => {
          // Inline progress on the user's message bubble
          // so the user sees feedback directly in the conversation.
          // (Voice turns never upload documents → userMsgId is undefined.)
          if (userMsgId) {
            useChatStore
              .getState()
              .addDigestProgress(capturedConvId, userMsgId, {
                filename: p.filename ?? "document",
                stage: p.stage as
                  | "started"
                  | "extracting_text"
                  | "extracting_images"
                  | "chunking"
                  | "describing_images"
                  | "embedding"
                  | "persisting"
                  | "done"
                  | "error",
                percent: p.percent,
                details: p.details,
                documentId: p.document_id,
                totalChunks: p.total_chunks,
                totalImages: p.total_images,
              });
          }
        },
        onDocumentDigestDone: (doc: {
          filename: string;
          total_chunks: number;
          total_images: number;
        }) => {
          // Final "done" item so the inline indicator shows completion
          if (userMsgId) {
            useChatStore
              .getState()
              .addDigestProgress(capturedConvId, userMsgId, {
                filename: doc.filename,
                stage: "done",
                percent: 100,
                details: `${doc.total_chunks} chunks, ${doc.total_images} image(s)`,
                totalChunks: doc.total_chunks,
                totalImages: doc.total_images,
              });
          }
        },
        onDocumentDigestError: (info: { filename?: string; error: string }) => {
          if (userMsgId) {
            useChatStore
              .getState()
              .addDigestProgress(capturedConvId, userMsgId, {
                filename: info.filename ?? "document",
                stage: "error",
                percent: 100,
                details: info.error,
                error: info.error,
              });
          }
        },
        onToolCallStart: (toolCall: ToolCallResult) => {
          const s = useChatStore.getState();
          s.startToolCallBlock(capturedConvId, assistantMsgId, toolCall);
          streamedToolTypes.set(toolCall.id, toolCall.type);
          streamedToolCalls.set(toolCall.id, {
            agent: toolCall.agent,
            toolName: toolCall.toolName,
            title: toolCall.title,
            exitCode: toolCall.exitCode,
          });

          // A rejected attempt is visible, but never ran in the workspace.
          if (toolCall.status !== "running") return;

          if (
            toolCall.sandboxId &&
            useSandboxStore.getState().sandboxId !== toolCall.sandboxId
          ) {
            void useSandboxStore
              .getState()
              .activateSandbox(toolCall.sandboxId, toolCall.sandbox);
          }

          if (toolCall.type === "code_exec") {
            if (!toolCall.sandboxId && !useSandboxStore.getState().sandboxId) {
              void useSandboxStore
                .getState()
                .loadForConversation(capturedConvId);
            }
            terminalToolIds.add(toolCall.id);
            if (!useUIStore.getState().activeSideTab) setRightPanelOpen(true);
            setRightPanelTab("code", true);
            if (toolCall.language === "shell" && toolCall.code) {
              addTerminalLine(`$ ${toolCall.code}`);
            } else {
              addTerminalLine(generalCodeExecCommand(toolCall.id));
            }
          } else if (toolCall.type === "preview") {
            if (!useUIStore.getState().activeSideTab) setRightPanelOpen(true);
            setRightPanelTab("preview", true);
          } else if (toolCall.type === "sandbox") {
            if (!useUIStore.getState().activeSideTab) setRightPanelOpen(true);
            setRightPanelTab("code", true);
          }
        },
        onToolCallUpdate: (
          toolCallId: string,
          updates: Partial<ToolCallResult>,
        ) => {
          useChatStore
            .getState()
            .updateToolCallBlock(
              capturedConvId,
              assistantMsgId,
              toolCallId,
              updates,
            );
          const { approval } = updates;
          if (approval?.status === "waiting" && approval.id) {
            waitingApprovals.set(toolCallId, approval.id);
            notifyApprovalWaiting(
              {
                conversationId: capturedConvId,
                conversationTitle:
                  useChatStore
                    .getState()
                    .conversations.find((item) => item.id === capturedConvId)
                    ?.title || t("chat.newChat"),
                origin,
              },
              { ...approval, id: approval.id },
            );
          } else if (approval || updates.status) {
            closeWaitingApproval(toolCallId);
          }
          if (
            updates.sandboxId &&
            useSandboxStore.getState().sandboxId !== updates.sandboxId
          ) {
            void useSandboxStore
              .getState()
              .activateSandbox(updates.sandboxId, updates.sandbox);
          }
          if (terminalToolIds.has(toolCallId) && updates.output) {
            const context = streamedToolCalls.get(toolCallId);
            const output = formatCodeExecOutput(updates.output, {
              coder: context?.agent === "coder" || Boolean(context?.toolName),
              toolName: context?.toolName,
              title: updates.title ?? context?.title,
              exitCode: updates.exitCode ?? context?.exitCode,
            });
            if (output) addTerminalLine(output);
          }
          if (updates.previewUrl) {
            selectPreview(updates.previewUrl, updates.previewPort);
            if (!useUIStore.getState().activeSideTab) setRightPanelOpen(true);
            setRightPanelTab("preview", true);
          }
          if (
            updates.refreshFiles ||
            (updates.status === "completed" &&
              streamedToolTypes.get(toolCallId) === "file_write")
          ) {
            void useSandboxStore.getState().fetchFileTree();
          }
          if (updates.status === "completed" || updates.status === "error") {
            terminalToolIds.delete(toolCallId);
            streamedToolTypes.delete(toolCallId);
            streamedToolCalls.delete(toolCallId);
          }
        },
        onDone: () => {
          closeWaitingApprovals();
          const current = useChatStore
            .getState()
            .conversations.find((c) => c.id === capturedConvId)
            ?.messages.find((m) => m.id === assistantMsgId);
          if (
            current?.completionStatus !== "interrupted" &&
            current?.completionStatus !== "error"
          ) {
            useChatStore
              .getState()
              .updateMessage(capturedConvId, assistantMsgId, {
                completionStatus: "completed",
              });
          }
          if (current?.responseVersions) {
            const completed = {
              ...current,
              responseVersions: undefined,
              responseVersionIndex: undefined,
              isStreaming: false,
              completionStatus:
                current.completionStatus === "streaming"
                  ? ("completed" as const)
                  : current.completionStatus,
            };
            useChatStore
              .getState()
              .updateMessage(capturedConvId, assistantMsgId, {
                responseVersions: [...current.responseVersions, completed],
                responseVersionIndex: current.responseVersions.length,
              });
          }
          useChatStore
            .getState()
            .setStreaming(capturedConvId, assistantMsgId, false);
          if (
            current?.completionStatus !== "interrupted" &&
            current?.completionStatus !== "error" &&
            !automationMonitoring
          ) {
            const completedConversation = useChatStore
              .getState()
              .conversations.find((item) => item.id === capturedConvId);
            if (!completedConversation?.temporary)
              notifyResponseCompleted({
                conversationId: capturedConvId,
                responseId: assistantMsgId,
                conversationTitle:
                  completedConversation?.title || t("chat.newChat"),
                origin,
                responsePreview: completionPreview(current?.content ?? ""),
              });
          }
          // Only redirect if the stream generation matches (user hasn't navigated away)
          // and this conversation was created from the home page.
          if (
            capturedIsFromHomePage &&
            streamGenerationRef.current === capturedGeneration
          ) {
            log("Stream done — navigating to /%s (replace)", capturedConvId);
            navigate(`/${capturedConvId}`, { replace: true });
          }
        },
        onInterrupted: () => {
          finishInterruptedThinking();
          useChatStore
            .getState()
            .updateMessage(capturedConvId, assistantMsgId, {
              completionStatus: "interrupted",
              activeActivities: [],
            });
        },
        onError: (error: string) => {
          finishInterruptedThinking();
          useChatStore
            .getState()
            .appendErrorBlock(capturedConvId, assistantMsgId, error);
          useChatStore
            .getState()
            .setStreaming(capturedConvId, assistantMsgId, false);
          const failed = useChatStore
            .getState()
            .conversations.find((c) => c.id === capturedConvId)
            ?.messages.find((m) => m.id === assistantMsgId);
          if (failed?.responseVersions) {
            useChatStore
              .getState()
              .updateMessage(capturedConvId, assistantMsgId, {
                responseVersions: [
                  ...failed.responseVersions,
                  {
                    ...failed,
                    responseVersions: undefined,
                    responseVersionIndex: undefined,
                    isStreaming: false,
                    completionStatus: "error",
                  },
                ],
                responseVersionIndex: failed.responseVersions.length,
              });
          }
          // Still redirect even on error so the URL reflects the conversation
          // (only if the user hasn't navigated away)
          if (
            capturedIsFromHomePage &&
            streamGenerationRef.current === capturedGeneration
          ) {
            navigate(`/${capturedConvId}`, { replace: true });
          }
        },
      };
    },
    [
      navigate,
      addTerminalLine,
      selectPreview,
      setRightPanelOpen,
      setRightPanelTab,
    ],
  );

  // ── Handle sending a message ──
  const handleSend = useCallback(
    async (
      content: string,
      options?: {
        modelOverride?: string;
        reuseUserMessageId?: string;
        regenerateMessageId?: string;
        resumeCoderTaskId?: string;
        shrug?: boolean;
        images?: File[];
        documents?: File[];
        selectedSourceIds?: string[];
        pinnedArtifact?: PinnedArtifact;
        selectedSourceTitles?: Record<string, string>;
      },
    ) => {
      const store = useChatStore.getState();

      // Determine which conversation to use
      let convId = effectiveConvId;
      if (
        isChatStreaming(store.conversations, convId) ||
        store.isChangingBranch ||
        conv?.saving
      )
        return;
      const isFromHomePage = !urlConvId && !pendingConvId;

      if (convId && artifactDraft?.conversationId === convId) {
        // History state survives reloads. Discard the composer draft when
        // sending, while the message below keeps its pinned source.
        const { pathname, search, hash, state } = location;
        const nextState = { ...state };
        delete nextState.artifactChatDraft;
        navigate(
          { pathname, search, hash },
          { replace: true, state: nextState },
        );
      } else if (convId?.startsWith("local-")) {
        const savedId = await store.saveLocalConversation(convId);
        if (savedId !== convId) {
          convId = savedId;
          setPendingConvId(convId);
          navigate(`/${convId}`, { replace: true });
        }
      } else if (!convId) {
        log("No active conversation — creating one...");
        convId = await store.createConversation(temporary);
        if (temporary) setTemporaryMode(false);
        log(`Created conversation: ${convId}`);

        // Make the durable conversation addressable before starting any
        // potentially long-running title generation or agent work.
        if (isFromHomePage) {
          setPendingConvId(convId);
          navigate(`/${convId}`, { replace: true });
        }
      }

      if (!temporary)
        log(
          `handleSend  content=${content.slice(0, 60)}  modelOverride=${options?.modelOverride}  images=${options?.images?.length ?? 0}  docs=${options?.documents?.length ?? 0}`,
        );

      // Use model override if provided, otherwise use selected model
      const modelForMessage = options?.modelOverride ?? store.selectedModel;

      // Build messages array for the API BEFORE adding new messages to the store.
      const convBeforeSend = useChatStore
        .getState()
        .conversations.find((c) => c.id === convId);
      const regenerationIndex = options?.regenerateMessageId
        ? (convBeforeSend?.messages.findIndex(
            (m) => m.id === options.regenerateMessageId,
          ) ?? -1)
        : -1;
      const history = options?.regenerateMessageId
        ? regenerationHistory(
            convBeforeSend?.messages ?? [],
            options.regenerateMessageId,
          )
        : (convBeforeSend?.messages ?? []);
      if (!history) return;
      if (
        options?.reuseUserMessageId &&
        (history[history.length - 1]?.id !== options.reuseUserMessageId ||
          history[history.length - 1]?.role !== "user")
      )
        return;
      const allMessages = [
        ...history.map((m) => ({
          role: m.role,
          content: m.content,
        })),
        ...(options?.regenerateMessageId || options?.reuseUserMessageId
          ? []
          : [{ role: "user" as const, content }]),
      ];

      // Now add the user and assistant messages to the store for UI display
      // Capture the user message ID so we can attach document digestion
      // progress events to it later (real-time inline progress indicator).
      const userMsgId =
        options?.regenerateMessageId || options?.reuseUserMessageId
          ? history[history.length - 1].id
          : store.addMessage(convId, {
              role: "user",
              content,
              shrugOverlay: options?.shrug,
              hasImage: !!(options?.images && options.images.length > 0),
              hasDocument: !!(
                options?.documents && options.documents.length > 0
              ),
              imageCount: options?.images?.length ?? 0,
              localImageFiles: options?.images,
              localDocumentFiles: options?.documents,
              documentCount: options?.documents?.length ?? 0,
              selectedSourceIds: options?.selectedSourceIds,
              pinnedArtifact: options?.pinnedArtifact,
              selectedSourceTitles: options?.selectedSourceTitles,
            });
      const previousResponse =
        regenerationIndex >= 0
          ? convBeforeSend!.messages[regenerationIndex]
          : undefined;
      const versions = previousResponse
        ? (previousResponse.responseVersions ?? [
            { ...previousResponse, responseVersions: undefined },
          ])
        : undefined;
      const assistantMsgId =
        options?.regenerateMessageId ??
        store.addMessage(convId, {
          role: "assistant",
          content: "",
          model: options?.resumeCoderTaskId ? undefined : modelForMessage,
        });
      if (previousResponse) {
        store.updateMessage(convId, assistantMsgId, {
          content: "",
          blocks: [],
          deliverables: [],
          generationDuration: undefined,
          completedAt: undefined,
          completionStatus: "streaming",
          activeActivities: [],
          model: modelForMessage,
          responseVersions: versions,
          responseVersionIndex: versions!.length,
        });
      }
      store.setStreaming(convId, assistantMsgId, true);

      // Optimistic preview title from the first user message — shows
      // instantly in the sidebar while the backend generates the real LLM
      // title (the `conversation_title` SSE event replaces this preview
      // once it arrives).
      const currentConv = useChatStore
        .getState()
        .conversations.find((c) => c.id === convId);
      if (
        currentConv &&
        currentConv.messages.length <= 2 &&
        (!currentConv.title || currentConv.title === "New Chat")
      ) {
        const text = content.trim();
        const title =
          text.length > 40
            ? text.slice(0, 40) + "..."
            : text || currentConv.title;
        useChatStore.setState((s) => ({
          conversations: s.conversations.map((c) =>
            c.id === convId ? { ...c, title } : c,
          ),
        }));
      }

      // Capture values for the closure — these won't change after this point
      const capturedConvId = convId;
      const capturedIsFromHomePage = isFromHomePage;

      // Shared callbacks (identical behavior to the pre-voice inline
      // object — the voice pipeline reuses the same function).
      const callbacks = buildStreamCallbacks(capturedConvId, assistantMsgId, {
        userMsgId,
        content,
        isFromHomePage: capturedIsFromHomePage && !temporary,
        origin: "text",
      });

      const streamOptions = {
        conversationId: capturedConvId,
        temporary,
        userMessageId: userMsgId,
        attachmentSourceMessageId:
          options?.reuseUserMessageId || options?.regenerateMessageId
            ? (history[history.length - 1]?.attachmentSourceMessageId ??
              userMsgId)
            : userMsgId,
        activeMessageIds: [
          ...new Set([
            ...history.flatMap((m) => [
              m.id,
              ...(m.attachmentSourceMessageId
                ? [m.attachmentSourceMessageId]
                : []),
            ]),
            userMsgId,
          ]),
        ],
        modelOverride: options?.modelOverride,
        shrug: options?.shrug,
        reuseUserMessageId: options?.reuseUserMessageId,
        regenerateMessageId: options?.regenerateMessageId,
        resumeCoderTaskId: options?.resumeCoderTaskId,
        selectedSourceIds: options?.selectedSourceIds,
        pinnedArtifact: options?.pinnedArtifact,
      };

      try {
        // If there are file attachments, use the multipart endpoint
        if (
          (options?.images && options.images.length > 0) ||
          (options?.documents && options.documents.length > 0)
        ) {
          log("Calling streamChatWithFiles...");
          await streamChatWithFiles(
            allMessages,
            modelForMessage,
            callbacks,
            {
              images: options.images,
              documents: options.documents,
            },
            streamOptions,
          );
        } else {
          // Use the regular JSON streaming endpoint
          log(
            `Calling streamChat  model=${modelForMessage}  convId=${capturedConvId}  messages=${allMessages.length}`,
          );
          await streamChat(
            options?.resumeCoderTaskId
              ? [{ role: "user", content }]
              : allMessages,
            modelForMessage,
            callbacks,
            streamOptions,
          );
        }
      } catch (error) {
        if (DEMO_MODE) {
          // Fallback to demo mode if backend is unreachable
          await streamChatDemo(content, callbacks);
        } else {
          // streamChat / streamChatWithFiles already handle errors via onError callback.
          // Anything else must not leave an empty answer behind.
          const currentMsg = useChatStore
            .getState()
            .conversations.find((c) => c.id === capturedConvId)
            ?.messages.find((m) => m.id === assistantMsgId);
          if (!currentMsg?.content && !currentMsg?.blocks?.length)
            callbacks.onError(error instanceof Error ? error.message : "");
        }
      }
    },
    [
      effectiveConvId,
      temporary,
      conv?.saving,
      urlConvId,
      pendingConvId,
      artifactDraft,
      location,
      navigate,
      addTerminalLine,
      setRightPanelOpen,
      setRightPanelTab,
      buildStreamCallbacks,
    ],
  );

  // ── Voice session (one per ChatArea; drives the same store) ──
  const voiceSession = useVoiceSession({
    conversationId: effectiveConvId,
    temporary,
    buildStreamCallbacks,
    onConversationCreated: (convId) => {
      setTemporaryMode(false);
      setPendingConvId(convId);
      navigate(`/${convId}`, { replace: true });
    },
  });

  // The backend owns active agent turns, so a browser reload only detaches
  // this viewer. Once the conversation snapshot is hydrated, reconnect and
  // replay the buffered SSE events into a fresh live assistant bubble.
  const resumedConversationsRef = useRef(new Set<string>());
  useEffect(() => {
    if (
      !urlConvId ||
      useChatStore
        .getState()
        .conversations.some((c) => c.id === urlConvId && c.temporary) ||
      hydratedConvId !== urlConvId ||
      resumedConversationsRef.current.has(urlConvId) ||
      // Still attached: the user only went to another chat and back.
      hasActiveStream(urlConvId)
    ) {
      return;
    }

    // A normal home -> conversation navigation can happen after the agent's
    // `done` event while the backend is still finishing memory/title work.
    // That is not a reload recovery: the completed local assistant already
    // owns the response. Reconnect only when persistence says the assistant
    // is still streaming, or when the page was reloaded before the first
    // assistant snapshot and the latest durable message is still the user.
    const hydratedMessages =
      useChatStore.getState().conversations.find((c) => c.id === urlConvId)
        ?.messages ?? [];
    const hasStreamingAssistant = hydratedMessages.some(
      (message) =>
        message.role === "assistant" &&
        message.completionStatus === "streaming",
    );
    const latestHydratedMessage = hydratedMessages[hydratedMessages.length - 1];
    if (!hasStreamingAssistant && latestHydratedMessage?.role !== "user") {
      return;
    }
    resumedConversationsRef.current.add(urlConvId);

    void resumeChatStream(urlConvId, async () => {
      const store = useChatStore.getState();
      // Refresh after the reconnect endpoint chooses its persisted checkpoint.
      // This closes the race where another round commits between initial page
      // hydration and establishing the replacement SSE connection.
      await store.loadMessages(urlConvId);
      const refreshedStore = useChatStore.getState();
      const current = refreshedStore.conversations.find(
        (c) => c.id === urlConvId,
      );
      const persisted = [...(current?.messages ?? [])]
        .reverse()
        .find(
          (message) =>
            message.role === "assistant" &&
            message.completionStatus === "streaming",
        );
      // The run can finish between opening the SSE connection and refreshing
      // its durable snapshot. In that case the final reply is already loaded.
      const latest = current?.messages[current.messages.length - 1];
      if (!persisted && latest?.role === "assistant") return null;

      const assistantMsgId =
        persisted?.id ??
        refreshedStore.addMessage(urlConvId, {
          role: "assistant",
          content: "",
          // Routing sentinels are not user-facing model labels.
          model: current?.model === "external" ? undefined : current?.model,
          completionStatus: "streaming",
        });

      // Keep the DB-persisted Markdown blocks. The backend resumes after its
      // latest persisted round and sends only the not-yet-saved live tail.
      refreshedStore.updateMessage(urlConvId, assistantMsgId, {
        completionStatus: "streaming",
      });
      refreshedStore.setStreaming(urlConvId, assistantMsgId, true);
      return buildStreamCallbacks(urlConvId, assistantMsgId, {
        content: "",
        isFromHomePage: false,
        origin:
          persisted?.modality === "voice" ||
          latestHydratedMessage?.modality === "voice"
            ? "voice"
            : "text",
      });
    })
      .then((connected) => {
        if (!connected && hasStreamingAssistant) {
          void useChatStore.getState().loadMessages(urlConvId);
        }
      })
      .catch(async (error) => {
        log("Failed to resume stream for %s: %s", urlConvId, String(error));
        resumedConversationsRef.current.delete(urlConvId);
        // The server knows best how the answer ended. When it cannot tell,
        // end the answer here, or the chat would stay blocked.
        await useChatStore.getState().loadMessages(urlConvId);
        useChatStore
          .getState()
          .failStreamingMessages(urlConvId, t("errors.answerLost"));
      });
  }, [urlConvId, hydratedConvId, buildStreamCallbacks]);

  const handleStopResponse = useCallback(() => {
    if (responseTransportForStop(voiceState) === "voice") {
      voiceSession.interruptSpeaking();
      return;
    }
    void stopActiveStream(effectiveConvId);
  }, [voiceState, voiceSession, effectiveConvId]);

  // Listen for regenerate events from MessageBubble
  useEffect(() => {
    const handler = (e: Event) => {
      const {
        content,
        conversationId,
        selectedSourceIds,
        pinnedArtifact,
        selectedSourceTitles,
        regenerateMessageId,
        reuseUserMessageId,
        images,
        documents,
      } = (e as CustomEvent).detail;
      // Only the copy on screen answers, or the question would be sent twice.
      if (conversationId !== effectiveConvId || !drawMessages) return;
      const { command } = parseSlashCommand(content);
      handleSend(content, {
        reuseUserMessageId,
        regenerateMessageId,
        images,
        documents,
        modelOverride: command?.modelOverride,
        shrug: command?.shrug,
        selectedSourceIds,
        pinnedArtifact,
        selectedSourceTitles,
      });
    };
    window.addEventListener("regenerate-message", handler);
    return () => window.removeEventListener("regenerate-message", handler);
  }, [effectiveConvId, handleSend, drawMessages]);

  useEffect(() => {
    const handler = (event: Event) => {
      const { conversationId, prompt } = (event as CustomEvent).detail;
      if (
        notebookMode &&
        conversationId === effectiveConvId &&
        chatRoot.current?.getClientRects().length
      ) {
        handleSend(prompt, { modelOverride: undefined, shrug: false });
      }
    };
    window.addEventListener("notebook-prompt", handler);
    return () => window.removeEventListener("notebook-prompt", handler);
  }, [notebookMode, effectiveConvId, handleSend]);

  // Partial-transcript ghost bubble — visible while the user is speaking
  // (listening/processing states), replaced by the persisted user message
  // on `user_message`.
  const showPartialBubble =
    (voiceState === "listening" || voiceState === "processing") &&
    partialTranscript.length > 0;
  return (
    <div
      ref={chatRoot}
      className="relative flex flex-col h-full overflow-hidden bg-background"
    >
      {/* Header — quiet, aligned to the content column */}
      <div className={notebookMode ? "hidden" : "px-4 pt-3 pb-2 sm:px-6"}>
        <div className="max-w-210 mx-auto flex items-center gap-2">
          <MobileMenuButton />
          <h2
            dir="auto"
            className="align-interface text-[13.5px] font-medium text-foreground truncate"
          >
            {conv?.title ?? t("sidebar.newChat")}
          </h2>
          {conv &&
            !conv.temporary &&
            !conv.isNotebook &&
            !conv.id.startsWith("local-") &&
            !home && (
              <ProjectChatControls
                key={conv.id}
                chat={conv}
                disabled={isStreaming || voiceState !== "inactive"}
              />
            )}
          {home && (
            <Button
              type="button"
              size="sm"
              variant={temporaryMode ? "secondary" : "ghost"}
              className="ms-auto shrink-0"
              aria-pressed={temporaryMode}
              disabled={voiceState !== "inactive" || isStreaming}
              onClick={() => setTemporaryMode((enabled) => !enabled)}
            >
              <Clock />
              {t("temporaryChat.title")}
            </Button>
          )}
          {conv?.temporary && (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              className="ms-auto shrink-0"
              disabled={
                conv.saving ||
                voiceState !== "inactive" ||
                !messages.length ||
                isStreaming
              }
              onClick={() => void saveTemporary()}
            >
              {conv.saving ? (
                <Loader2 className="motion-safe:animate-spin" />
              ) : (
                <Save />
              )}
              {t(conv.saving ? "temporaryChat.saving" : "temporaryChat.save")}
            </Button>
          )}
        </div>
        {temporary && (
          <p className="mx-auto mt-1.5 max-w-210 text-xs text-muted-foreground">
            {t("temporaryChat.description")}
          </p>
        )}
        {conv?.temporary && saveErrorId === conv.id && (
          <p
            role="alert"
            className="mx-auto mt-1.5 max-w-210 text-xs text-danger"
          >
            {t("temporaryChat.saveError")}
          </p>
        )}
      </div>

      <VoiceCallPanel
        onToggleMute={voiceSession.toggleVoice}
        onEnd={voiceSession.stopVoice}
        onStopResponse={handleStopResponse}
      />

      {/* Messages or Welcome */}
      {isLoadingConv ? (
        <div className="flex-1 flex items-center justify-center">
          <div className="flex items-center gap-2 text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            <span className="text-[13px]">{t("chat.loadingConversation")}</span>
          </div>
        </div>
      ) : convError && messages.length === 0 ? (
        <div className="mx-auto w-full max-w-210 flex-1 px-4 pt-8 sm:px-6">
          <LoadError
            error={convError}
            onRetry={() => setConvAttempt((count) => count + 1)}
          />
        </div>
      ) : messages.length === 0 && !effectiveConvId ? (
        <WelcomeScreen onSend={handleSend} />
      ) : (
        <div ref={scrollRootRef} className="relative flex-1 min-h-0">
          <ScrollArea className="h-full">
            <div className="max-w-210 mx-auto px-4 sm:px-6 pt-8 pb-10 space-y-6">
              {notebookMode && messages.length === 0 && (
                <div className="py-16 text-center space-y-3">
                  <Brain className="size-8 mx-auto text-muted-foreground" />
                  <h2 className="text-lg font-medium">
                    {t("notebooks.chatWelcome")}
                  </h2>
                  <p className="text-sm text-muted-foreground max-w-sm mx-auto">
                    {t("notebooks.chatGuidance")}
                  </p>
                </div>
              )}
              {(drawMessages ? messages : []).map((msg, i) => {
                // Briefly flash the last assistant bubble when the user
                // interrupted the assistant (barge-in feedback).
                const isFlashTarget =
                  flashActive &&
                  msg.role === "assistant" &&
                  i === messages.length - 1;
                return (
                  <div
                    key={msg.id}
                    className={cn(
                      isFlashTarget && "voice-interrupt-flash rounded-2xl",
                    )}
                  >
                    <ErrorBoundary size="message" resetKey={msg}>
                      <MessageBubble
                        message={msg}
                        conversationId={effectiveConvId!}
                      />
                    </ErrorBoundary>
                  </div>
                );
              })}
            </div>
          </ScrollArea>

          {/* Floating scroll-to-bottom — appears when scrolled up */}
          {showScrollButton && (
            <button
              onClick={scrollToBottom}
              aria-label={t("chat.scrollToBottom")}
              title={t("chat.scrollToBottom")}
              className="absolute bottom-4 left-1/2 -translate-x-1/2 flex h-9 w-9 items-center justify-center rounded-full bg-card border border-border/60 text-muted-foreground shadow-[0_8px_30px_var(--color-shadow-soft)] transition-colors hover:bg-surface-hover hover:text-foreground animate-fade-in"
            >
              <ChevronDown className="h-4.5 w-4.5" />
            </button>
          )}
        </div>
      )}

      {/* Memory extraction indicator — appears below the latest assistant
          message while extraction runs and for a few seconds after it
          completes, then fades out. The input is re-enabled on
          generation_done so the user can keep typing while extraction
          runs in the background. */}
      {(isExtracting || lastExtraction) && (
        <MemoryExtractionIndicator
          isExtracting={isExtracting}
          lastExtraction={lastExtraction}
          onDismiss={() => useMemoryStore.getState().clearLastExtraction()}
          t={t}
        />
      )}

      {/* Partial transcript ghost bubble — transient user-style bubble
          while the user speaks; replaced by the persisted user message. */}
      {showPartialBubble && (
        <div className="px-4 pb-1.5 sm:px-6 animate-fade-in">
          <div className="max-w-210 mx-auto flex justify-end">
            <div
              className="max-w-[85%] md:max-w-[75%] rounded-xl bg-secondary px-4 py-2.5 flex items-start gap-2"
              aria-live="polite"
            >
              <Mic className="w-3.5 h-3.5 mt-0.5 shrink-0 text-muted-foreground" />
              <p
                className="whitespace-pre-wrap leading-relaxed"
                style={{ fontSize: "var(--app-font-size)" }}
              >
                {partialTranscript}
                <span className="voice-typing-dots" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </span>
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Not before its messages are known. */}
      {!(convError && messages.length === 0) && (
        <InputArea
          taskActivity={
            <CoderTaskPanel
              conversationId={temporary ? null : effectiveConvId}
              streaming={isStreaming}
              onResume={(id) =>
                handleSend(t("coderTask.resumeMessage"), {
                  resumeCoderTaskId: id,
                })
              }
            />
          }
          sourceGrounded={notebookMode}
          conversationId={effectiveConvId}
          canDelegateToCoder={!temporary && !notebookMode && (home || !!conv)}
          temporary={temporary}
          saving={conv?.saving}
          onSend={handleSend}
          isStreaming={isStreaming}
          onStartVoice={voiceSession.toggleVoice}
          onStopResponse={handleStopResponse}
        />
      )}
    </div>
  );
}

// ─── Memory extraction indicator ──────────────────────────────────────

function MemoryExtractionIndicator({
  isExtracting,
  lastExtraction,
  onDismiss,
  t,
}: {
  isExtracting: boolean;
  lastExtraction: { count: number; timestamp: number } | null;
  onDismiss: () => void;
  t: (key: string, params?: Record<string, string | number>) => string;
}) {
  // Auto-dismiss the "✓ done" state after 4 seconds
  useEffect(() => {
    if (!isExtracting && lastExtraction) {
      const timer = setTimeout(onDismiss, 4000);
      return () => clearTimeout(timer);
    }
  }, [isExtracting, lastExtraction, onDismiss]);

  if (isExtracting) {
    return (
      <div className="flex items-center justify-center gap-1.5 px-4 py-1.5 animate-in fade-in slide-in-from-bottom-1 duration-200">
        <Brain className="w-3 h-3 text-primary animate-pulse" />
        <span className="text-[11.5px] text-muted-foreground">
          {t("brain.memories.extracting")}
        </span>
      </div>
    );
  }

  if (lastExtraction) {
    const count = lastExtraction.count;
    return (
      <div className="flex items-center justify-center gap-1.5 px-4 py-1.5 animate-in fade-in slide-in-from-bottom-1 duration-200">
        <Check className="w-3 h-3 text-success" />
        <span className="text-[11.5px] text-muted-foreground">
          {count === 1
            ? t("brain.memories.extracted")
            : t("brain.memories.extractedN", { count })}
        </span>
      </div>
    );
  }

  return null;
}
