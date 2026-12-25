// Loaded on demand by syntaxHighlighter.ts. The named import matters: without
// it, the grammars of every known language would be part of the app.
import { common, createStarryNight } from "@wooorm/starry-night";
import tsx from "@wooorm/starry-night/source.tsx";

export function createHighlighter() {
  return createStarryNight([
    ...common.map((grammar) =>
      grammar.scopeName === "text.html.basic"
        ? { ...grammar, extensions: [...grammar.extensions, ".html"] }
        : grammar,
    ),
    {
      // TSX also parses JavaScript JSX; the common JS grammar only colors JS.
      ...tsx,
      extensions: [...tsx.extensions, ".jsx"],
      names: [...tsx.names, "jsx", "javascriptreact"],
    },
  ]);
}
