import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Sparkles, Loader2, Undo2 } from "lucide-react";
import { imagesClient } from "@/api/imagesClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

interface Props {
  prompt: string;
  disabled: boolean;
  onApply: (prompt: string) => void;
  onBusyChange: (busy: boolean) => void;
  /** More prompt actions, beside the enhance button. */
  children?: ReactNode;
}

export function PromptEnhancer({
  prompt,
  disabled,
  onApply,
  onBusyChange,
  children,
}: Props) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [suggestion, setSuggestion] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [undo, setUndo] = useState<{
    original: string;
    applied: string;
  } | null>(null);
  const active = useRef<AbortController | null>(null);
  const currentPrompt = useRef(prompt);
  currentPrompt.current = prompt;

  useEffect(() => {
    setSuggestion(null);
    setError(null);
    active.current?.abort();
    active.current = null;
    setBusy(false);
    onBusyChange(false);
    return () => {
      active.current?.abort();
      active.current = null;
      onBusyChange(false);
    };
  }, [prompt, onBusyChange]);

  function cancel() {
    active.current?.abort();
    active.current = null;
    setBusy(false);
    onBusyChange(false);
  }

  async function enhance() {
    if (busy || disabled || !prompt.trim()) return;
    const source = prompt;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    onBusyChange(true);
    setError(null);
    setSuggestion(null);
    try {
      const result = await imagesClient.enhancePrompt(
        source,
        controller.signal,
      );
      if (controller.signal.aborted || currentPrompt.current !== source) return;
      if (
        typeof result.prompt !== "string" ||
        !result.prompt.trim() ||
        result.prompt.length > 4000
      )
        throw new Error(t("images.enhanceFailed"));
      setSuggestion(result.prompt);
    } catch (reason) {
      if (!controller.signal.aborted && currentPrompt.current === source)
        setError(errorText(reason, t("images.enhanceFailed")));
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
        onBusyChange(false);
      }
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {busy ? (
          <>
            <span
              role="status"
              className="inline-flex items-center gap-2 text-xs text-muted-foreground"
            >
              <Loader2 className="size-3.5 animate-spin" />
              {t("images.enhancingPrompt")}
            </span>
            <Button type="button" variant="ghost" size="sm" onClick={cancel}>
              {t("images.cancel")}
            </Button>
          </>
        ) : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled || !prompt.trim()}
            onClick={() => void enhance()}
          >
            <Sparkles className="size-3.5" />
            {t("images.enhancePrompt")}
          </Button>
        )}
        {!busy && undo && prompt === undo.applied && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={disabled}
            onClick={() => {
              onApply(undo.original);
              setUndo(null);
            }}
          >
            <Undo2 className="size-3.5" />
            {t("images.undoPrompt")}
          </Button>
        )}
        {children}
      </div>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      {suggestion !== null && (
        <div className="space-y-2 rounded-xl border border-border bg-secondary/30 p-3">
          <label
            htmlFor="enhanced-prompt"
            className="block text-xs font-medium"
          >
            {t("images.promptSuggestion")}
          </label>
          <p className="text-xs text-muted-foreground">
            {t("images.reviewPrompt")}
          </p>
          <textarea
            dir={textDirection(suggestion)}
            id="enhanced-prompt"
            className="min-h-40 w-full resize-y rounded-lg border border-border bg-background p-3 text-sm leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            maxLength={4000}
            value={suggestion}
            disabled={disabled}
            onChange={(event) => setSuggestion(event.target.value)}
          />
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              disabled={disabled || !suggestion.trim()}
              onClick={() => {
                setUndo({ original: prompt, applied: suggestion });
                onApply(suggestion);
                setSuggestion(null);
              }}
            >
              {t("images.applyPrompt")}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setSuggestion(null)}
            >
              {t("images.discardPrompt")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
