/**
 * The last lists shown in Learn. Going back to a tab shows them right away
 * instead of an empty page, while a fresh copy loads.
 */
export type LearnListKey = "decks" | "notebooks" | "notes" | "quizzes";

const FRESH_MS = 2000;
const lists = new Map<LearnListKey, { at: number; items: unknown[] }>();

export function keepLearnList(key: LearnListKey, items: unknown[]) {
  lists.set(key, { at: Date.now(), items });
}

export function learnList<T>(key: LearnListKey): T[] | undefined {
  return lists.get(key)?.items as T[] | undefined;
}

/** True just after loading, so the overview does not ask twice. */
export function isFreshLearnList(key: LearnListKey): boolean {
  return Date.now() - (lists.get(key)?.at ?? 0) < FRESH_MS;
}

/** Call after deleting something, so it does not show again for a moment. */
export function forgetLearnLists() {
  lists.clear();
}
