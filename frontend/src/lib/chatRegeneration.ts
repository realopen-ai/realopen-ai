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

type Turn = { id: string; role: string; content: string };

export type RetryPlan =
  { regenerateMessageId: string } | { reuseUserMessageId: string } | "send";

/**
 * How to answer a question again. A question that failed to send may never
 * have reached the server: `saved` holds the messages the server has, `shown`
 * the ones on screen, and `index` is the place of the answer on screen.
 */
export function retryPlan(
  shown: Turn[],
  saved: Turn[],
  index: number,
): RetryPlan {
  const question = saved[index - 1];
  if (
    question?.role !== "user" ||
    (saved.length < shown.length &&
      question.content.trim() !== shown[index - 1].content.trim())
  )
    return "send";
  const answer = saved[index];
  if (answer?.role === "assistant") return { regenerateMessageId: answer.id };
  return answer ? "send" : { reuseUserMessageId: question.id };
}
