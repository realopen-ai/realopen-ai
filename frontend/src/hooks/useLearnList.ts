import { useEffect, useState } from "react";

import { errorText } from "@/lib/errorText";
import {
  isFreshLearnList,
  keepLearnList,
  learnList,
  type LearnListKey,
} from "@/lib/learnLists";

/** A Learn list: the last known one at once, then a fresh copy. */
export function useLearnList<T>(
  key: LearnListKey,
  load: (signal: AbortSignal) => Promise<T[]>,
) {
  const [items, setItems] = useState(() => learnList<T>(key));
  const [error, setError] = useState("");
  useEffect(() => {
    if (isFreshLearnList(key)) return;
    const controller = new AbortController();
    load(controller.signal)
      .then((found) => {
        keepLearnList(key, found);
        setItems(found);
        setError("");
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    return () => controller.abort();
  }, [key, load]);
  return { items, error };
}
