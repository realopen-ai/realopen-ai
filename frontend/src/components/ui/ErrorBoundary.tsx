import { Component, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

type Size = "app" | "page" | "message";

interface Props {
  children: ReactNode;
  /** Show the content again when this changes, such as after leaving a page. */
  resetKey?: unknown;
  size?: Size;
}

function ErrorNotice({
  error,
  size,
  onRetry,
}: {
  error: Error;
  size: Size;
  onRetry: () => void;
}) {
  const t = useT();
  if (size === "message") {
    return (
      <p role="alert" className="py-2 text-[13px] text-muted-foreground">
        {t("crash.message")}
      </p>
    );
  }
  return (
    <div
      role="alert"
      className={`flex w-full flex-col items-center justify-center gap-3 bg-background p-6 text-center ${size === "app" ? "min-h-screen" : "h-full min-h-64"}`}
    >
      <h2 className="text-[15px] font-semibold text-foreground">
        {t("crash.title")}
      </h2>
      <p className="max-w-md text-[13.5px] text-muted-foreground">
        {t("crash.description")}
      </p>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" onClick={onRetry}>
          {t("crash.retry")}
        </Button>
        <Button size="sm" onClick={() => window.location.reload()}>
          {t("crash.reload")}
        </Button>
      </div>
      <details className="max-w-md text-xs text-muted-foreground">
        <summary className="cursor-pointer">{t("crash.details")}</summary>
        <p dir="ltr" className="mt-2 wrap-anywhere font-mono">
          {error.message}
        </p>
      </details>
    </div>
  );
}

/** Keeps an error in one part of the app from blanking all of it. */
export class ErrorBoundary extends Component<Props, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  componentDidUpdate(previous: Props) {
    if (this.state.error && previous.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <ErrorNotice
        error={this.state.error}
        size={this.props.size ?? "page"}
        onRetry={() => this.setState({ error: null })}
      />
    );
  }
}
