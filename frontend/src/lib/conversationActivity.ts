import type { Conversation } from "@/store/chatStore";

/** A conversation is generating while any of its messages is still live. */
export function isConversationStreaming(
  conversation: Pick<Conversation, "messages">,
): boolean {
  return conversation.messages.some((message) => message.isStreaming);
}

/** A live answer that cannot go on before the user allows or refuses an action. */
export function isWaitingForApproval(
  conversation: Pick<Conversation, "messages">,
): boolean {
  return conversation.messages.some(
    (message) =>
      message.isStreaming &&
      message.blocks?.some(
        ({ toolCall }) =>
          toolCall?.status === "running" &&
          toolCall.approval?.status === "waiting",
      ),
  );
}

/** Whether one chat is answering. The others may answer at the same time. */
export function isChatStreaming(
  conversations: Pick<Conversation, "id" | "messages">[],
  id: string | null | undefined,
): boolean {
  const conversation = conversations.find((c) => c.id === id);
  return !!conversation && isConversationStreaming(conversation);
}
