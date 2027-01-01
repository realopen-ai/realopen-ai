import { useEffect, useRef } from "react";
import { DraftLink, type SavedName } from "@/lib/studioSaved";

/** Keep a studio draft the same in every browser. `text` is what the user types. */
export function useSharedDraft<T>(
  name: SavedName,
  draft: T,
  text: (draft: T) => string,
  apply: (saved: unknown) => void,
) {
  const link = useRef<DraftLink<T> | null>(null);
  const latest = useRef({ draft, text, apply });
  latest.current = { draft, text, apply };
  useEffect(() => {
    const opened = new DraftLink<T>(name, latest.current.draft, (value) =>
      latest.current.text(value),
    );
    link.current = opened;
    void opened.open((saved) => latest.current.apply(saved));
    return () => opened.close();
  }, [name]);
  useEffect(() => link.current?.change(draft), [draft]);
}
