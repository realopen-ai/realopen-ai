import { formatBytes } from "@/lib/format";
import { chatModelGroups } from "@/lib/chatModels";
import { textDirection } from "@/lib/textDirection";
import type { ArtifactChatDraft, PinnedArtifact } from "@/api/artifactsClient";
import {
  useState,
  useRef,
  useEffect,
  useLayoutEffect,
  useMemo,
  type ReactNode,
} from "react";
import {
  Send,
  Paperclip,
  Globe,
  ChevronDown,
  Check,
  Cpu,
  Slash,
  Sparkles,
  Brain,
  BrainCircuit,
  Search,
  Layers,
  ClipboardList,
  AlignLeft,
  SmilePlus,
  X,
  Image as ImageIcon,
  FileText,
  Library,
  List,
  Code2,
  PhoneCall,
  Square,
  Mic,
  Loader2,
} from "lucide-react";
import { useLocation } from "react-router-dom";
import { useImageViewerStore } from "@/store/imageViewerStore";
import { useUIStore } from "@/store/uiStore";
import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
} from "@/components/ui/tooltip";
import { useChatStore } from "@/store/chatStore";
import { spokenLanguage, t, useT } from "@/store/settingsStore";
import { useVoiceStore } from "@/voice/voiceStore";
import { voiceErrorText } from "@/voice/voiceErrorText";
import { microphoneBlocked } from "@/lib/insecurePage";
import { DropHint } from "@/components/ui/DropHint";
import { LoadError } from "@/components/ui/LoadError";
import {
  chatDrafts as drafts,
  type AttachedFile,
  type SourceSelection,
} from "@/lib/chatDrafts";
import { DOCUMENT_TYPES, pastedFiles, sortFiles } from "@/lib/attachFiles";
import { useFileDrop } from "@/lib/useFileDrop";
import { cn } from "@/lib/utils";
import {
  DictationRecorder,
  appendDictation,
  transcribe,
} from "@/voice/dictation";
import { DictationWaveform, WAVEFORM_BARS } from "./DictationWaveform";
import { CommandSourcePicker } from "./CommandSourcePicker";
import { SelectedCommandSources } from "./SelectedCommandSources";

const sourceCommands = new Set([
  "find",
  "note",
  "flashcards",
  "quiz",
  "summarize",
]);

// ─── Slash Command Definitions ────────────────────────────────────

export interface SlashCommand {
  name: string;
  descriptionKey: string;
  icon: React.ReactNode;
  /** If true, this command changes the model for this message only */
  modelOverride?: string;
  /** If true, this command adds the shrug overlay */
  shrug?: boolean;
  requiresText?: boolean;
}

export const slashCommands: SlashCommand[] = [
  {
    name: "shrug",
    descriptionKey: "input.slash.shrug",
    icon: <SmilePlus className="w-4 h-4" />,
    shrug: true,
  },
  {
    name: "think",
    descriptionKey: "input.slash.think",
    icon: <Brain className="w-4 h-4" />,
    modelOverride: "default_reasoning",
  },
  {
    name: "nothink",
    descriptionKey: "input.slash.nothink",
    icon: <BrainCircuit className="w-4 h-4" />,
    requiresText: true,
  },
  {
    name: "imagine",
    descriptionKey: "input.slash.imagine",
    icon: <Sparkles className="w-4 h-4" />,
  },
  {
    name: "library",
    descriptionKey: "input.slash.library",
    icon: <Library className="w-4 h-4" />,
    requiresText: true,
  },
  {
    name: "sources",
    descriptionKey: "input.slash.sources",
    icon: <List className="w-4 h-4" />,
  },
  {
    name: "web",
    descriptionKey: "input.slash.web",
    icon: <Globe className="w-4 h-4" />,
    requiresText: true,
  },
  {
    name: "coder",
    descriptionKey: "input.slash.coder",
    icon: <Code2 className="w-4 h-4" />,
    requiresText: true,
  },
  {
    name: "find",
    descriptionKey: "input.slash.find",
    icon: <Search className="w-4 h-4" />,
    requiresText: true,
  },
  {
    name: "note",
    descriptionKey: "input.slash.note",
    icon: <FileText className="w-4 h-4" />,
  },
  {
    name: "flashcards",
    descriptionKey: "input.slash.flashcards",
    icon: <Layers className="w-4 h-4" />,
  },
  {
    name: "quiz",
    descriptionKey: "input.slash.quiz",
    icon: <ClipboardList className="w-4 h-4" />,
    requiresText: true,
  },
  {
    name: "summarize",
    descriptionKey: "input.slash.summarize",
    icon: <AlignLeft className="w-4 h-4" />,
  },
];

// ─── Slash Command Menu ───────────────────────────────────────────

type SlashCommandOption = SlashCommand & { disabledReasonKey?: string };

function SlashCommandMenu({
  commands,
  selectedIndex,
  onSelect,
}: {
  commands: SlashCommandOption[];
  selectedIndex: number;
  onSelect: (cmd: SlashCommand) => void;
}) {
  const translate = useT();
  const listRef = useRef<HTMLDivElement>(null);
  const selectedCommandRef = useRef<HTMLButtonElement>(null);

  useLayoutEffect(() => {
    const list = listRef.current;
    const selected = selectedCommandRef.current;
    if (!list || !selected) return;

    const viewport = list.getBoundingClientRect();
    const item = selected.getBoundingClientRect();
    if (item.top < viewport.top) {
      list.scrollTop += item.top - viewport.top;
    } else if (item.bottom > viewport.bottom) {
      list.scrollTop += item.bottom - viewport.bottom;
    }
  }, [commands, selectedIndex]);

  return (
    <div className="absolute bottom-full start-0 end-0 mb-2 max-w-3xl mx-auto z-40">
      <div className="bg-popover border border-border rounded-xl shadow-2xl overflow-hidden">
        <div className="px-3 py-2 border-b border-border/50">
          <div className="flex items-center gap-1.5 text-muted-foreground">
            <Slash className="w-3.5 h-3.5" />
            <span className="text-[12px] font-medium">{t("input.slash")}</span>
            <span className="ms-auto flex items-center gap-1 text-[11px] text-muted-foreground">
              <kbd className="inline-flex items-center justify-center px-1.5 py-0.5 rounded bg-secondary border border-border/50 text-[11px] font-mono leading-none">
                ↹
              </kbd>
              <span>autocomplete</span>
            </span>
          </div>
        </div>
        <div ref={listRef} className="py-1 max-h-50 overflow-y-auto">
          {commands.length === 0 ? (
            <div className="px-3 py-4 text-center text-[12px] text-muted-foreground">
              {t("input.slash.noCommands")}
            </div>
          ) : (
            commands.map((cmd, i) => (
              <button
                key={cmd.name}
                ref={i === selectedIndex ? selectedCommandRef : undefined}
                onClick={() => onSelect(cmd)}
                disabled={!!cmd.disabledReasonKey}
                className={cn(
                  "w-full flex items-center gap-3 px-3 py-2.5 text-start transition-colors",
                  i === selectedIndex && "bg-accent",
                  cmd.disabledReasonKey
                    ? "cursor-not-allowed text-muted-foreground"
                    : "text-foreground",
                  i !== selectedIndex &&
                    !cmd.disabledReasonKey &&
                    "hover:bg-accent/50",
                )}
              >
                <div
                  className={cn(
                    "w-7 h-7 rounded-lg flex items-center justify-center shrink-0",
                    i === selectedIndex && !cmd.disabledReasonKey
                      ? "bg-primary/15 text-primary"
                      : "bg-secondary text-muted-foreground",
                  )}
                >
                  {cmd.icon}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-[13px] font-medium">/{cmd.name}</span>
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    {translate(cmd.disabledReasonKey ?? cmd.descriptionKey)}
                  </p>
                </div>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

// ─── File Attachment Preview ──────────────────────────────────────

function AttachmentPreview({
  attachment,
  onRemove,
}: {
  attachment: AttachedFile;
  onRemove: () => void;
}) {
  const isImage = attachment.type === "image";

  return (
    <div className="relative group flex items-center gap-2 px-2 py-1.5 rounded-lg bg-secondary/50 border border-border/50 max-w-40">
      {isImage && attachment.previewUrl ? (
        <img
          src={attachment.previewUrl}
          alt={attachment.file.name}
          className="w-8 h-8 rounded object-cover shrink-0"
        />
      ) : (
        <div className="w-8 h-8 rounded bg-secondary flex items-center justify-center shrink-0 text-muted-foreground">
          {isImage ? (
            <ImageIcon className="w-4 h-4" />
          ) : (
            <FileText className="w-4 h-4" />
          )}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <p
          dir="auto"
          className="align-interface text-[11px] text-foreground truncate"
        >
          {attachment.file.name}
        </p>
        <p className="text-[11px] text-muted-foreground">
          {formatBytes(attachment.file.size)}
        </p>
      </div>
      <button
        onClick={onRemove}
        className="absolute -top-1.5 -end-1.5 w-4.5 h-4.5 rounded-full bg-destructive text-destructive-foreground flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity"
      >
        <X className="w-3 h-3" />
      </button>
    </div>
  );
}

// ─── Parsed command result ────────────────────────────────────────

export interface ParsedSlashCommand {
  command: SlashCommand | null;
  remainingContent: string;
}

export function parseSlashCommand(input: string): ParsedSlashCommand {
  const trimmed = input.trim();
  // Only parse if starts with /
  if (!trimmed.startsWith("/"))
    return { command: null, remainingContent: input };

  const [prefix] = trimmed.split(/\s+/, 1);
  const cmdName = prefix.slice(1).toLowerCase();

  const cmd = slashCommands.find((c) => c.name === cmdName);
  if (!cmd) return { command: null, remainingContent: input };

  return {
    command: cmd,
    remainingContent: trimmed.slice(prefix.length).trimStart(),
  };
}

// ─── Input Area ───────────────────────────────────────────────────

export function InputArea({
  onSend,
  isStreaming,
  onStartVoice,
  onStopResponse,
  sourceGrounded = false,
  conversationId = null,
  canDelegateToCoder = false,
  temporary = false,
  taskActivity,
  saving = false,
}: {
  onSend: (
    message: string,
    options?: {
      modelOverride?: string;
      shrug?: boolean;
      images?: File[];
      documents?: File[];
      selectedSourceIds?: string[];
      pinnedArtifact?: PinnedArtifact;
      selectedSourceTitles?: Record<string, string>;
    },
  ) => void;
  isStreaming: boolean;
  /** Open the call surface and immediately connect/start listening. */
  onStartVoice: () => void;
  /** Stop the current text or voice response, preserving partial output. */
  onStopResponse: () => void;
  /** Notebook attachments are managed through its selected-source panel. */
  sourceGrounded?: boolean;
  conversationId?: string | null;
  canDelegateToCoder?: boolean;
  temporary?: boolean;
  taskActivity?: ReactNode;
  saving?: boolean;
}) {
  useT();
  const canAttach = !sourceGrounded;
  const composerImage = useImageViewerStore((s) => s.composerImage);
  const mobileTab = useUIStore((s) => s.mobileTab);
  const location = useLocation();
  const consumedDraft = useRef<string | null>(null);
  const artifactDraft = (
    location.state as { artifactChatDraft?: ArtifactChatDraft } | null
  )?.artifactChatDraft;
  const draftKey = conversationId ?? "";
  const [input, setInput] = useState(() => drafts.get(draftKey)?.input ?? "");
  const isChangingBranch = useChatStore((state) => state.isChangingBranch);
  const [sourceSelection, setSourceSelection] = useState<
    SourceSelection | undefined
  >(() => drafts.get(draftKey)?.sourceSelection);
  const dictationConversation = useChatStore((s) => s.activeConversationId);
  const [dictation, setDictation] = useState<
    "idle" | "starting" | "recording" | "transcribing"
  >("idle");
  const [dictationError, setDictationError] = useState(false);
  // Speech that could not be transcribed, kept so that it can be sent again.
  const [failedSpeech, setFailedSpeech] = useState<ArrayBuffer | null>(null);
  const [dictationLevels, setDictationLevels] = useState<number[]>(
    Array(WAVEFORM_BARS).fill(0),
  );
  const dictationRef = useRef<DictationRecorder | null>(null);
  const dictationAbort = useRef<AbortController | null>(null);
  const dictationTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dictationMounted = useRef(true);
  useEffect(() => {
    dictationMounted.current = true;
    setDictation("idle");
    setDictationError(false);
    setFailedSpeech(null);
    return () => {
      dictationMounted.current = false;
      dictationRef.current?.dispose();
      dictationRef.current = null;
      dictationAbort.current?.abort();
      if (dictationTimer.current) clearTimeout(dictationTimer.current);
    };
  }, [dictationConversation]);
  const stopDictation = async () => {
    if (dictationTimer.current) clearTimeout(dictationTimer.current);
    setDictation("transcribing");
    const recorder = dictationRef.current;
    try {
      const pcm = await recorder!.stop();
      if (dictationMounted.current && dictationRef.current === recorder)
        await sendSpeech(pcm);
    } catch {
      if (dictationMounted.current && dictationRef.current === recorder)
        setDictationError(true);
    } finally {
      recorder?.dispose();
      if (dictationMounted.current && dictationRef.current === recorder)
        setDictation("idle");
    }
  };
  const sendSpeech = async (pcm: ArrayBuffer) => {
    const controller = new AbortController();
    dictationAbort.current = controller;
    setDictation("transcribing");
    setDictationError(false);
    setFailedSpeech(null);
    try {
      const text = await transcribe(pcm, controller.signal, spokenLanguage());
      if (controller.signal.aborted) return;
      setInput((draft) => appendDictation(draft, text));
      textareaRef.current?.focus();
    } catch {
      if (controller.signal.aborted) return;
      setDictationError(true);
      setFailedSpeech(pcm);
    }
    setDictation("idle");
  };
  const toggleDictation = async () => {
    if (dictation === "recording") return stopDictation();
    if (dictation !== "idle" || saving) return;
    setDictationError(false);
    setFailedSpeech(null);
    setDictation("starting");
    setDictationLevels(Array(WAVEFORM_BARS).fill(0));
    const recorder = new DictationRecorder((level) => {
      if (dictationMounted.current && dictationRef.current === recorder) {
        setDictationLevels((levels) => [...levels.slice(1), level]);
      }
    });
    dictationRef.current = recorder;
    try {
      await recorder.start();
      if (!dictationMounted.current || dictationRef.current !== recorder)
        return;
      setDictation("recording");
      dictationTimer.current = setTimeout(() => void stopDictation(), 300000);
    } catch {
      recorder.dispose();
      if (dictationMounted.current && dictationRef.current === recorder) {
        setDictationError(true);
        setDictation("idle");
      }
    }
  };
  const [showSlashMenu, setShowSlashMenu] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [attachments, setAttachments] = useState<AttachedFile[]>(
    () => drafts.get(draftKey)?.attachments ?? [],
  );

  // ── Voice state (global store — one session per ChatArea) ──
  const voiceState = useVoiceStore((s) => s.voiceState);
  const voiceError = useVoiceStore((s) => s.voiceError);
  const clearVoiceError = useVoiceStore((s) => s.clearVoiceError);
  const readiness = useVoiceStore((s) => s.readiness);
  const voiceSetupDisabled = readiness !== null && !readiness.ready;
  const missingItems = readiness?.missing ?? [];
  const voiceDisabledReason = voiceSetupDisabled
    ? missingItems.length > 0
      ? `${t("voice.button.setupRequired")} — ${missingItems.join(", ")}`
      : t("voice.button.setupRequired")
    : null;
  const models = useChatStore((s) => s.models);
  const modelsError = useChatStore((s) => s.modelsError);
  const loadModels = useChatStore((s) => s.loadModels);
  const selectedModel = useChatStore((s) => s.selectedModel);
  const setSelectedModel = useChatStore((s) => s.setSelectedModel);
  const [showModelMenu, setShowModelMenu] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (
      !composerImage ||
      !canAttach ||
      saving ||
      composerImage.conversationId !== (conversationId ?? null) ||
      !textareaRef.current?.getClientRects().length ||
      textareaRef.current.closest("[inert]") ||
      useImageViewerStore.getState().composerImage !== composerImage
    )
      return;
    const file = composerImage.file;
    const previewUrl = URL.createObjectURL(file);
    setAttachments((prev) => [...prev, { file, type: "image", previewUrl }]);
    useImageViewerStore.getState().consumeAttachment();
    window.setTimeout(() => textareaRef.current?.focus(), 0);
  }, [
    composerImage,
    canAttach,
    saving,
    conversationId,
    location.pathname,
    mobileTab,
  ]);
  useEffect(() => {
    if (!artifactDraft) {
      if (consumedDraft.current !== null) {
        consumedDraft.current = null;
        setInput("");
        setSourceSelection(undefined);
      }
      return;
    }
    if (
      temporary ||
      sourceGrounded ||
      artifactDraft.conversationId !== (conversationId ?? null) ||
      location.key === consumedDraft.current
    )
      return;
    consumedDraft.current = location.key;
    const { command, source, title } = artifactDraft;
    // The page was reloaded after more was written: keep that text.
    const draft = drafts.get(artifactDraft.conversationId ?? "");
    if (
      draft?.input.startsWith(`/${command} `) &&
      draft.sourceSelection?.pinnedArtifact?.artifact_id === source.artifact_id
    )
      return;
    setInput(`/${command} `);
    setSourceSelection({
      conversationId: artifactDraft.conversationId,
      command,
      ids: [source.artifact_id],
      titles: { [source.artifact_id]: title },
      pinnedArtifact: source,
    });
    textareaRef.current?.focus();
  }, [artifactDraft, conversationId, location.key, sourceGrounded, temporary]);

  // ── One draft per conversation ──
  // Runs after the effect above, which clears a prefilled text on leaving.
  const draftKeyRef = useRef(draftKey);
  const draftLoading = useRef(false);
  useEffect(() => {
    const previous = draftKeyRef.current;
    if (previous === draftKey) return;
    draftKeyRef.current = draftKey;
    draftLoading.current = true;
    // The same conversation, now saved under its real ID.
    if (
      previous.startsWith("local-") &&
      !useChatStore.getState().conversations.some((c) => c.id === previous)
    ) {
      draftLoading.current = false;
      drafts.move(previous, draftKey);
      return;
    }
    const draft = drafts.get(draftKey);
    setAttachments(draft?.attachments ?? []);
    setRefusedFiles([]);
    if (artifactDraft && consumedDraft.current === location.key) return;
    setInput(draft?.input ?? "");
    setSourceSelection(draft?.sourceSelection);
  }, [draftKey, artifactDraft, location.key]);
  // The copy of the composer that the screen size hides never changes its
  // text, so it does not write over the draft of the visible one.
  useEffect(() => {
    // Right after a change of chat, this is still the draft of the last one.
    if (draftLoading.current) {
      draftLoading.current = false;
      return;
    }
    drafts.set(draftKeyRef.current, {
      input,
      attachments,
      sourceSelection,
      temporary,
    });
  }, [draftKey, input, attachments, sourceSelection, temporary]);
  // Files attached before a reload come back a moment after the page.
  useEffect(() => {
    void drafts.restored.then(() => {
      const files = drafts.get(draftKeyRef.current)?.attachments;
      if (files?.length) setAttachments(files);
    });
  }, []);
  const sourcePickerRef = useRef<{ openFromComposer: () => void }>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const composerRef = useRef<HTMLDivElement>(null);
  const [refusedFiles, setRefusedFiles] = useState<string[]>([]);

  // ── Slash menu filtering ──
  const slashFilter = useMemo(() => {
    const trimmed = input.trimStart();
    if (!trimmed.startsWith("/")) return "";
    const firstWord = trimmed.split(/\s/)[0].slice(1);
    if (trimmed.includes(" ")) return "";
    return firstWord.toLowerCase();
  }, [input]);

  const filteredCommands = useMemo(() => {
    if (!slashFilter && !showSlashMenu) return [];
    return slashCommands
      .filter(
        (cmd) =>
          (!sourceGrounded || !["library", "web"].includes(cmd.name)) &&
          (canDelegateToCoder || temporary || cmd.name !== "coder") &&
          cmd.name.startsWith(slashFilter),
      )
      .map<SlashCommandOption>((cmd) =>
        temporary && cmd.name === "coder"
          ? { ...cmd, disabledReasonKey: "input.slash.coderTemporary" }
          : cmd,
      );
  }, [
    slashFilter,
    showSlashMenu,
    sourceGrounded,
    canDelegateToCoder,
    temporary,
  ]);

  // Show menu when typing / at start
  useEffect(() => {
    const trimmed = input.trimStart();
    if (trimmed.startsWith("/") && !trimmed.includes(" ")) {
      setShowSlashMenu(true);
      setSelectedIndex(0);
    } else {
      setShowSlashMenu(false);
    }
  }, [input]);

  useEffect(() => {
    const ta = textareaRef.current;
    if (ta) {
      ta.style.height = "auto";
      ta.style.height = Math.min(ta.scrollHeight, 180) + "px";
    }
  }, [input]);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node))
        setShowModelMenu(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  useEffect(() => {
    if (!showModelMenu) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Only the menu closes, nothing behind it.
      e.preventDefault();
      e.stopPropagation();
      setShowModelMenu(false);
      menuRef.current?.querySelector("button")?.focus();
    };
    document.addEventListener("keydown", handler, true);
    return () => document.removeEventListener("keydown", handler, true);
  }, [showModelMenu]);

  const handleSlashSelect = (cmd: SlashCommand) => {
    const trimmed = input.trimStart();
    const parts = trimmed.split(/\s+/);
    const afterCommand = parts.slice(1).join(" ");

    const newInput = `/${cmd.name} ${afterCommand.trim()}`;
    setInput(newInput);
    setShowSlashMenu(false);

    setTimeout(() => textareaRef.current?.focus(), 0);
  };

  // ── File attachment handling ──

  const addFiles = (files: File[]) => {
    const { accepted, refused } = sortFiles(files);
    setRefusedFiles(refused);
    setAttachments((prev) => [
      ...prev,
      ...accepted.map((added) =>
        added.type === "image"
          ? { ...added, previewUrl: URL.createObjectURL(added.file) }
          : added,
      ),
    ]);
    textareaRef.current?.focus();
  };
  const canAddFiles = canAttach && !isStreaming && !saving;
  const isDropping = useFileDrop(composerRef, canAddFiles, addFiles);

  const removeAttachment = (index: number) => {
    setAttachments((prev) => {
      const removed = prev[index];
      if (removed?.previewUrl) URL.revokeObjectURL(removed.previewUrl);
      return prev.filter((_, i) => i !== index);
    });
  };

  const { command, remainingContent } = parseSlashCommand(input);
  const sourceCommand =
    command && sourceCommands.has(command.name) ? command.name : null;
  const selectedSourceIds =
    sourceSelection &&
    !(temporary && sourceSelection.pinnedArtifact) &&
    sourceSelection.conversationId === (conversationId ?? null) &&
    sourceSelection.command === sourceCommand
      ? sourceSelection.ids
      : [];
  const pinnedArtifact = selectedSourceIds.length
    ? sourceSelection?.pinnedArtifact
    : undefined;
  const commandNeedsText =
    command?.requiresText &&
    !remainingContent &&
    !(command.name === "quiz" && pinnedArtifact);
  const commandUnavailable = !canDelegateToCoder && command?.name === "coder";

  const handleSend = () => {
    if (dictation !== "idle") return;
    const trimmed = input.trim();
    if (
      (!trimmed && (!canAttach || attachments.length === 0)) ||
      isStreaming ||
      saving ||
      isChangingBranch ||
      commandNeedsText ||
      commandUnavailable
    )
      return;

    // Separate attachments into images and documents
    const images = attachments
      .filter((a) => a.type === "image")
      .map((a) => a.file);
    const documents = attachments
      .filter((a) => a.type === "document")
      .map((a) => a.file);

    onSend(trimmed, {
      modelOverride: command?.modelOverride,
      shrug: command?.shrug,
      images: canAttach && images.length > 0 ? images : undefined,
      documents: canAttach && documents.length > 0 ? documents : undefined,
      pinnedArtifact,
      selectedSourceIds: selectedSourceIds.length
        ? selectedSourceIds
        : undefined,
      selectedSourceTitles: selectedSourceIds.length
        ? sourceSelection?.titles
        : undefined,
    });

    // Cleanup preview URLs
    for (const a of attachments) {
      if (a.previewUrl) URL.revokeObjectURL(a.previewUrl);
    }

    setInput("");
    setSourceSelection(undefined);
    setAttachments([]);
    setRefusedFiles([]);
    setShowSlashMenu(false);
    if (textareaRef.current) textareaRef.current.style.height = "auto";
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (
      e.key === "ArrowUp" &&
      !e.shiftKey &&
      !e.altKey &&
      !e.ctrlKey &&
      !e.metaKey &&
      !e.nativeEvent.isComposing &&
      sourcePickerRef.current
    ) {
      e.preventDefault();
      setShowSlashMenu(false);
      sourcePickerRef.current.openFromComposer();
      return;
    }

    // Slash menu navigation
    if (showSlashMenu && filteredCommands.length > 0) {
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setSelectedIndex((prev) =>
          prev <= 0 ? filteredCommands.length - 1 : prev - 1,
        );
        return;
      }
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setSelectedIndex((prev) =>
          prev >= filteredCommands.length - 1 ? 0 : prev + 1,
        );
        return;
      }
      if (e.key === "Tab" || e.key === "Enter") {
        const selected = filteredCommands[selectedIndex];
        if (selected) {
          if (e.key === "Enter" || !selected.disabledReasonKey)
            e.preventDefault();
          if (!selected.disabledReasonKey) handleSlashSelect(selected);
          return;
        }
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setShowSlashMenu(false);
        return;
      }
    }

    // Normal send
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const getSelectedModelLabel = () => {
    let desc: string | undefined;
    if (selectedModel === "default") {
      const m = models.find((m) => m.role === "default");
      desc = m?.description;
    } else {
      const m = models.find(
        (m) => m.id === selectedModel || m.role === selectedModel,
      );
      desc = m?.description;
    }
    // Concise collapsed label — the name only (e.g. "Qwen3.5 4B MLX").
    // Full description / id / size live inside the dropdown.
    if (desc) return desc.split("—")[0].split("(")[0].trim();
    return selectedModel === "default"
      ? t("input.defaultModel")
      : selectedModel;
  };

  const modelGroups = chatModelGroups(models);
  const selectedId = models.find((m) => (m.role || m.id) === selectedModel)?.id;

  const hasImages = canAttach && attachments.some((a) => a.type === "image");

  return (
    <div className="p-4 sm:px-6">
      <div className="max-w-210 mx-auto relative">
        <div className="flex items-start gap-2">
          <div className="peer mb-2 min-w-0 flex-1 empty:hidden">
            {taskActivity}
          </div>
          {voiceState === "inactive" && (
            <Button
              onClick={onStartVoice}
              disabled={voiceSetupDisabled || dictation !== "idle"}
              aria-label={voiceDisabledReason ?? t("voice.call.start")}
              title={voiceDisabledReason ?? t("voice.call.start")}
              className="h-9 w-9 shrink-0 rounded-full peer-empty:absolute peer-empty:-top-11 peer-empty:end-0 bg-primary text-primary-foreground shadow-lg cursor-pointer hover:bg-primary/90"
              size="icon-sm"
            >
              <PhoneCall className="h-4 w-4" />
            </Button>
          )}
        </div>
        {(dictation !== "idle" || dictationError) && (
          <p
            role="status"
            aria-live="polite"
            className="mb-2 text-xs text-muted-foreground"
          >
            {dictationError
              ? t(
                  microphoneBlocked()
                    ? "voice.error.micBlocked"
                    : "input.dictation.error",
                )
              : t(`input.dictation.${dictation}`)}
            {failedSpeech && (
              <button
                type="button"
                onClick={() => void sendSpeech(failedSpeech)}
                className="ms-1.5 cursor-pointer font-medium text-foreground underline underline-offset-2"
              >
                {t("common.retry")}
              </button>
            )}
          </p>
        )}
        {voiceError && voiceState === "inactive" && (
          <p role="alert" className="mb-2 break-words text-xs text-danger">
            {voiceErrorText(voiceError)}
            <button
              type="button"
              onClick={clearVoiceError}
              className="ms-1.5 cursor-pointer font-medium text-foreground underline underline-offset-2"
            >
              {t("voice.error.dismiss")}
            </button>
          </p>
        )}
        {refusedFiles.length > 0 && (
          <p role="alert" className="mb-2 break-words text-xs text-danger">
            {t("input.filesRefused", { files: refusedFiles.join(", ") })}
          </p>
        )}
        {/* Slash Command Menu */}
        {showSlashMenu && filteredCommands.length > 0 && (
          <SlashCommandMenu
            commands={filteredCommands}
            selectedIndex={selectedIndex}
            onSelect={handleSlashSelect}
          />
        )}

        {/* ── Composer — one cohesive floating input surface ── */}
        <div
          ref={composerRef}
          className="input-glow relative rounded-xl border border-border/70 bg-card shadow-[0_8px_30px_var(--color-shadow-soft)] transition-all"
        >
          {isDropping && <DropHint className="absolute inset-0 z-10" />}
          {/* Attachment Previews */}
          {canAttach && attachments.length > 0 && (
            <div className="flex flex-wrap gap-1.5 px-3.5 pt-3">
              {attachments.map((att, i) => (
                <AttachmentPreview
                  key={`${att.file.name}-${i}`}
                  attachment={att}
                  onRemove={() => removeAttachment(i)}
                />
              ))}
            </div>
          )}

          {sourceCommand &&
            (conversationId || pinnedArtifact) &&
            !isStreaming && (
              <div className="flex flex-wrap items-center gap-2 px-3.5 pt-3">
                {conversationId && !pinnedArtifact && (
                  <CommandSourcePicker
                    ref={sourcePickerRef}
                    key={`${conversationId}:${sourceCommand}`}
                    conversationId={conversationId}
                    temporary={temporary}
                    command={sourceCommand}
                    selected={selectedSourceIds}
                    onReturnToComposer={() => textareaRef.current?.focus()}
                    onChange={(ids, titles) =>
                      setSourceSelection({
                        conversationId,
                        command: sourceCommand,
                        ids,
                        titles,
                      })
                    }
                  />
                )}
                {selectedSourceIds.length > 0 && (
                  <SelectedCommandSources
                    ids={selectedSourceIds}
                    titles={sourceSelection?.titles}
                    conversationId={conversationId ?? null}
                    className="mt-0"
                    onRemove={(id) => {
                      setSourceSelection(
                        (selection) =>
                          selection && {
                            ...selection,
                            ids: selection.ids.filter(
                              (sourceId) => sourceId !== id,
                            ),
                          },
                      );
                      textareaRef.current?.focus();
                    }}
                  />
                )}
              </div>
            )}

          {/* Textarea — comfortable padding, autosizing */}
          {dictation === "recording" || dictation === "transcribing" ? (
            <DictationWaveform
              levels={dictationLevels}
              transcribing={dictation === "transcribing"}
            />
          ) : (
            <textarea
              dir={textDirection(input)}
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              onPaste={(e) => {
                const files = canAddFiles ? pastedFiles(e.clipboardData) : [];
                if (!files.length) return;
                e.preventDefault();
                addFiles(files);
              }}
              placeholder={
                hasImages ? t("input.imagePlaceholder") : t("input.placeholder")
              }
              className="w-full resize-none bg-transparent text-foreground placeholder:text-muted-foreground focus:outline-none px-4 pt-3.5 pb-1.5 min-h-13 max-h-45 leading-relaxed disabled:cursor-not-allowed disabled:opacity-60"
              style={{ fontSize: "var(--app-font-size)" }}
              rows={1}
              disabled={isStreaming}
              aria-label={t("input.placeholder")}
            />
          )}

          {/* Control row — inside the composer surface, no mini-borders */}
          <div className="flex items-center gap-1 px-2 pb-2.5 pt-1">
            <input
              ref={fileInputRef}
              type="file"
              accept={`image/*,${DOCUMENT_TYPES}`}
              multiple
              className="hidden"
              onChange={(e) => {
                addFiles(Array.from(e.target.files ?? []));
                // Reset the input so the same file can be selected again
                e.target.value = "";
              }}
            />

            {canAttach && (
              <Button
                variant="ghost"
                size="icon-sm"
                className="text-muted-foreground hover:text-foreground shrink-0"
                disabled={isStreaming}
                onClick={() => fileInputRef.current?.click()}
                aria-label={t("input.attachFiles")}
                title={t("input.attachFiles")}
              >
                <Paperclip className="h-4 w-4" />
              </Button>
            )}

            {/* Model selector — concise name + chevron, details in dropdown */}
            <div className="relative min-w-0 shrink" ref={menuRef}>
              <button
                onClick={() => {
                  if (!showModelMenu && modelsError) void loadModels();
                  setShowModelMenu(!showModelMenu);
                }}
                className="flex items-center gap-1.5 h-7 rounded-md px-2 text-[12px] text-muted-foreground hover:text-foreground hover:bg-surface-hover/60 transition-colors max-w-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50 disabled:pointer-events-none"
                disabled={isStreaming}
                aria-label={t("input.selectModel")}
                aria-expanded={showModelMenu}
              >
                <span className="flex h-3.5 w-3.5 items-center justify-center rounded-[5px] bg-primary/10 text-primary shrink-0">
                  <Cpu className="h-2.5 w-2.5" />
                </span>
                <span dir="auto" className="align-interface truncate">
                  {getSelectedModelLabel()}
                </span>
                {hasImages && (
                  <span className="text-[11px] px-1.5 py-0.5 rounded bg-primary/10 text-primary shrink-0">
                    {t("input.withVision")}
                  </span>
                )}
                <ChevronDown className="w-3 h-3 shrink-0" />
              </button>
              {showModelMenu && (
                <div className="absolute bottom-full mb-2 start-0 w-64 rounded-xl border border-border/60 bg-popover shadow-2xl z-50 max-h-70 overflow-y-auto py-1">
                  {modelsError && models.length === 0 && (
                    <div className="px-2">
                      <LoadError error={modelsError} onRetry={loadModels} />
                    </div>
                  )}
                  {modelGroups.map(([group, groupModels]) => (
                    <div key={group}>
                      <div className="px-3 pt-1.5 pb-1 text-[11px] font-semibold text-muted-foreground">
                        {t(`input.models.${group}`)}
                      </div>
                      {groupModels.map((m) => {
                        const isSelected = m.id === selectedId;
                        // Concise name (text before the "—" descriptor) as the
                        // primary line — full descriptor would truncate anyway.
                        const name = (m.description ?? m.id)
                          .split("—")[0]
                          .trim();
                        return (
                          <button
                            key={m.id + m.role}
                            onClick={() => {
                              setSelectedModel(m.role || m.id);
                              setShowModelMenu(false);
                            }}
                            className={cn(
                              "w-full text-start px-3 py-1.5 transition-colors",
                              isSelected
                                ? "bg-primary/10"
                                : "hover:bg-surface-hover/60",
                            )}
                          >
                            <div
                              className={cn(
                                "flex items-center gap-1.5 text-[12.5px]",
                                isSelected
                                  ? "font-medium text-foreground"
                                  : "text-foreground/90",
                              )}
                            >
                              <Check
                                className={cn(
                                  "w-3 h-3 shrink-0 text-primary",
                                  isSelected ? "opacity-100" : "opacity-0",
                                )}
                                aria-hidden="true"
                              />
                              <span
                                dir="auto"
                                className="align-interface truncate"
                              >
                                {name}
                              </span>
                            </div>
                            <div className="text-[11px] text-muted-foreground ps-4.5">
                              <span
                                dir="auto"
                                className="align-interface block truncate"
                              >
                                {m.id} · {m.size}
                              </span>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <span className="flex-1" />

            {/* Web search indicator — available automatically when needed */}
            {canAttach && (
              <Button
                variant="ghost"
                size="icon-sm"
                className="text-muted-foreground hover:text-foreground shrink-0"
                disabled={isStreaming}
                aria-label={t("input.webSearchAuto")}
                title={t("input.webSearchAuto")}
              >
                <Globe className="h-4 w-4" />
              </Button>
            )}

            {/* Voice — starts a voice call from the composer */}
            {voiceState === "inactive" && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => void toggleDictation()}
                    disabled={
                      isStreaming ||
                      dictation === "starting" ||
                      dictation === "transcribing" ||
                      readiness?.enabled === false
                    }
                    aria-label={
                      dictation === "recording"
                        ? t("input.dictation.stop")
                        : t("input.dictation.start")
                    }
                    className={cn(
                      "shrink-0",
                      dictation === "recording"
                        ? "text-danger animate-pulse"
                        : "text-muted-foreground",
                    )}
                  >
                    {dictation === "starting" ||
                    dictation === "transcribing" ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : dictation === "recording" ? (
                      <Square className="h-4 w-4" />
                    ) : (
                      <Mic className="h-4 w-4" />
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top">
                  {dictation === "recording"
                    ? t("input.dictation.stop")
                    : t("input.dictation.start")}
                </TooltipContent>
              </Tooltip>
            )}

            {/* Send / stop generation */}
            <Button
              onClick={isStreaming ? onStopResponse : handleSend}
              disabled={
                saving ||
                isChangingBranch ||
                (!isStreaming &&
                  (dictation !== "idle" ||
                    commandNeedsText ||
                    commandUnavailable ||
                    (!input.trim() &&
                      (!canAttach || attachments.length === 0))))
              }
              aria-label={
                isStreaming ? t("input.stopResponse") : t("input.send")
              }
              title={isStreaming ? t("input.stopResponse") : t("input.send")}
              size="icon"
              className={cn(
                "h-9 w-9 rounded-full shrink-0 transition-all",
                isStreaming
                  ? "bg-secondary border border-border/70 text-foreground hover:bg-surface-hover"
                  : input.trim() || (canAttach && attachments.length > 0)
                    ? "bg-primary hover:bg-primary/90 text-primary-foreground shadow-sm"
                    : "bg-secondary text-muted-foreground hover:bg-secondary disabled:opacity-100",
              )}
            >
              {isStreaming ? (
                <Square className="w-3 h-3 fill-current" />
              ) : (
                <Send className="h-4 w-4" />
              )}
            </Button>
          </div>
        </div>

        {/* Quiet disclaimer below the surface */}
        <p className="text-center text-[11px] text-muted-foreground mt-2 select-none">
          {t("input.runningLocally")}
        </p>
      </div>
    </div>
  );
}
