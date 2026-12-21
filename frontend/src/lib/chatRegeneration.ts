/** Regeneration reuses the preceding user turn and excludes later context. */
export function regenerationHistory<T extends { id: string; role: string }>(
  messages: T[],
  responseId: string,
): T[] | null {
  const index = messages.findIndex((message) => message.id === responseId);
  if (
    index < 1 ||
    messages[index].role !== "assistant" ||
    messages[index - 1].role !== "user"
  )
    return null;
  return messages.slice(0, index);
}
