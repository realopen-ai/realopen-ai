import { copyText } from "@/lib/insecurePage";
import { isValidElement, useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import { MarkdownImage } from "@/components/chat/MarkdownImage";
import { MarkdownLink } from "@/components/chat/MarkdownLink";
import { HighlightedCode } from "@/components/ui/HighlightedCode";
import { useT } from "@/store/settingsStore";

export function MarkdownCode({
  className,
  children,
}: {
  className?: string;
  children?: ReactNode;
  node?: unknown;
}) {
  return <code className={className}>{children}</code>;
}

export function MarkdownPre({ children }: { children?: ReactNode }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  if (!isValidElement<{ className?: string; children?: ReactNode }>(children))
    return <pre>{children}</pre>;
  const code = String(children.props.children ?? "").replace(/\n$/, "");
  const language = children.props.className?.match(/language-([^\s]+)/)?.[1];
  const copy = async () => {
    if (!(await copyText(code))) return;
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  };
  return (
    <div
      dir="ltr"
      className="chat-code-block my-3 overflow-hidden rounded-lg border border-border/60 bg-sandbox-bg"
    >
      <div className="flex h-8 items-center justify-between border-b border-border/40 bg-card/60 px-3">
        <span className="font-mono text-[11px] uppercase tracking-wider text-muted-foreground">
          {language || "code"}
        </span>
        <button
          type="button"
          onClick={() => void copy()}
          className="flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-muted-foreground hover:bg-surface-hover hover:text-foreground transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
          aria-label={t("common.copyCode")}
          title={t("common.copyCode")}
        >
          {copied ? (
            <Check className="h-3 w-3" />
          ) : (
            <Copy className="h-3 w-3" />
          )}
          {t(copied ? "common.copied" : "common.copy")}
        </button>
      </div>
      {/* padding is enforced by .prose .chat-code-block pre (12px) in index.css */}
      <pre className="m-0 overflow-x-auto border-0 bg-transparent p-3">
        <HighlightedCode code={code} language={language} />
      </pre>
    </div>
  );
}

/** A wide table scrolls by itself instead of running off a narrow screen. */
export function MarkdownTable({ children }: { children?: ReactNode }) {
  return (
    <div className="markdown-table" tabIndex={0}>
      <table>{children}</table>
    </div>
  );
}

export const markdownCodeComponents = {
  code: MarkdownCode,
  pre: MarkdownPre,
  table: MarkdownTable,
  img: MarkdownImage,
  a: MarkdownLink,
};
