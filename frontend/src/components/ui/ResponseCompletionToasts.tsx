import { useEffect, useState } from "react";
import { Check, ShieldQuestion, X } from "lucide-react";
import {
  openCompletedConversation,
  type ResponseCompletion,
} from "@/lib/responseNotifications";
import { useT } from "@/store/settingsStore";

type ToastItem = ResponseCompletion & { timeout?: number };

export function ResponseCompletionToasts() {
  const [items, setItems] = useState<ToastItem[]>([]);
  const t = useT();

  useEffect(() => {
    const remove = (id: string) =>
      setItems((current) => current.filter((item) => item.responseId !== id));
    const onClose = (event: Event) =>
      remove((event as CustomEvent<string>).detail);
    const onToast = (event: Event) => {
      const detail = (event as CustomEvent<ResponseCompletion>).detail;
      // A question stays until it is answered.
      const timeout = detail.waiting
        ? undefined
        : window.setTimeout(() => remove(detail.responseId), 6500);
      setItems((current) => [...current, { ...detail, timeout }]);
    };
    window.addEventListener("response-completion-toast", onToast);
    window.addEventListener("response-completion-close", onClose);
    return () => {
      window.removeEventListener("response-completion-toast", onToast);
      window.removeEventListener("response-completion-close", onClose);
    };
  }, []);

  const dismiss = (item: ToastItem) => {
    window.clearTimeout(item.timeout);
    setItems((current) =>
      current.filter((candidate) => candidate.responseId !== item.responseId),
    );
  };

  return (
    <div className="pointer-events-none fixed inset-e-4 top-4 z-100 flex w-[min(360px,calc(100vw-2rem))] flex-col gap-2">
      {items.map((item) => (
        <div
          key={item.responseId}
          role="status"
          className="pointer-events-auto flex cursor-pointer items-start gap-3 rounded-xl border border-border/70 bg-card p-3.5 shadow-[0_16px_48px_var(--color-shadow-strong)] animate-fade-in"
          onClick={() => {
            dismiss(item);
            openCompletedConversation(item.conversationId);
          }}
        >
          {item.waiting ? (
            <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
              <ShieldQuestion className="h-4 w-4" />
            </span>
          ) : (
            <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-success/10 text-success">
              <Check className="h-4 w-4" />
            </span>
          )}
          <div className="min-w-0 flex-1">
            {/* A click anywhere opens the chat; this one is for the keyboard. */}
            <button
              type="button"
              dir="auto"
              className="align-interface block w-full cursor-pointer rounded text-[13.5px] font-medium text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
            >
              {item.conversationTitle}
            </button>
            <div className="mt-1 max-h-20 overflow-hidden whitespace-pre-wrap wrap-break-word text-xs leading-relaxed text-muted-foreground">
              {item.responsePreview || t("notifications.responseCompleted")}
            </div>
          </div>
          <button
            type="button"
            aria-label={t("common.close")}
            className="rounded-md p-1 text-muted-foreground hover:bg-surface-hover hover:text-foreground"
            onClick={(event) => {
              event.stopPropagation();
              dismiss(item);
            }}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
