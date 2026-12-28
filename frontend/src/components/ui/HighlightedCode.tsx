import {
  createElement,
  memo,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  highlightCode,
  type HighlightNode,
  type HighlightResult,
} from "@/lib/syntaxHighlighter";
import { redrawDelay } from "@/lib/redrawPace";
import { cn } from "@/lib/utils";

const GROWING_DELAY_MS = 250;

function renderNode(node: HighlightNode, key: string): ReactNode {
  if (node.type === "text") return node.value;
  const properties = node.properties ?? {};
  const className = Array.isArray(properties.className)
    ? properties.className.join(" ")
    : properties.className;
  return createElement(
    node.tagName,
    { key, ...(className ? { className } : {}) },
    node.children.map((child, index) => renderNode(child, `${key}-${index}`)),
  );
}

export const HighlightedCode = memo(function HighlightedCode({
  code,
  language,
  filePath,
  className,
}: {
  code: string;
  language?: string;
  filePath?: string;
  className?: string;
}) {
  const kind = language || filePath;
  const [result, setResult] = useState<{
    code: string;
    kind?: string;
    highlighted: HighlightResult | null;
  } | null>(null);
  const latest = useRef({ code, language, filePath, kind });
  latest.current = { code, language, filePath, kind };
  const timer = useRef<number | undefined>(undefined);
  const mounted = useRef(true);
  const cost = useRef(0);

  // Code that is still being written keeps the colors it has: the new end
  // stays plain until the next turn.
  const usable =
    result?.kind === kind && code.startsWith(result?.code ?? "")
      ? result
      : null;

  useEffect(() => {
    if (timer.current !== undefined || (usable && usable.code === code)) return;
    timer.current = window.setTimeout(
      async () => {
        timer.current = undefined;
        const { kind, ...source } = latest.current;
        const started = performance.now();
        // Without colors the code stays readable.
        const highlighted = await highlightCode(source).catch(() => null);
        cost.current = performance.now() - started;
        if (mounted.current)
          setResult({ code: source.code, kind, highlighted });
      },
      usable ? Math.max(GROWING_DELAY_MS, redrawDelay(cost.current)) : 75,
    );
  }, [code, kind, usable]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      window.clearTimeout(timer.current);
      timer.current = undefined;
    };
  }, []);

  const colored = useMemo(
    () =>
      usable?.highlighted?.children.map((node, index) =>
        renderNode(node, String(index)),
      ),
    [usable],
  );

  return (
    <code className={cn("starry-night-code", className)}>
      {colored && usable ? (
        <>
          {colored}
          {code.slice(usable.code.length)}
        </>
      ) : (
        code
      )}
    </code>
  );
});
