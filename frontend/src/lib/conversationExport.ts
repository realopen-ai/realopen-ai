import { fetchConversationDetail } from "@/api/client";
import { formatDateTime } from "@/lib/format";
import {
  dtoToMessage,
  type Conversation,
  type Message,
} from "@/store/chatStore";
import { t } from "@/store/settingsStore";

/** The answer as it was written, without reasoning and tool details. */
function answerText(message: Message): string {
  const texts = (message.blocks ?? [])
    .filter((block) => block.type === "text" && !block.agent)
    .map((block) => block.content?.trim())
    .filter(Boolean);
  return texts.length ? texts.join("\n\n") : message.content.trim();
}

function attachments(message: Message): string {
  const counts = [
    message.hasImage &&
      t("chat.export.images", { count: message.imageCount || 1 }),
    message.hasDocument &&
      t("chat.export.documents", { count: message.documentCount || 1 }),
  ].filter(Boolean);
  return counts.length ? `_${counts.join(" · ")}_` : "";
}

export function conversationMarkdown(
  title: string,
  messages: Message[],
): string {
  const parts = [`# ${title.replace(/\s+/g, " ").trim()}`];
  for (const message of messages) {
    if (message.role === "system") continue;
    const user = message.role === "user";
    const files = (message.deliverables ?? []).map(
      (file) => `- ${file.filename}`,
    );
    const body = [
      user ? message.content.trim() : answerText(message),
      user ? attachments(message) : "",
      files.length ? `${t("chat.export.files")}\n\n${files.join("\n")}` : "",
    ].filter(Boolean);
    if (!body.length) continue;
    const author = t(user ? "chat.export.you" : "chat.export.assistant");
    parts.push(
      "---",
      `**${author}** · ${formatDateTime(message.createdAt)}`,
      ...body,
    );
  }
  return `${parts.join("\n\n")}\n`;
}

/** A name that every system accepts, in any language. */
export function exportFilename(title: string): string {
  const name = title
    // eslint-disable-next-line no-control-regex
    .replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ")
    .replace(/\s+/g, " ")
    .replace(/^[. ]+|[. ]+$/g, "");
  return `${[...name].slice(0, 80).join("").trim() || "conversation"}.md`;
}

/** Save a conversation as a Markdown file. Fails when it cannot be read. */
export async function exportConversation(conv: Conversation): Promise<void> {
  let { messages } = conv;
  if (!conv.temporary) {
    // The list only holds the messages of chats that were opened.
    const detail = await fetchConversationDetail(conv.id);
    if (!detail) throw new Error("Conversation not found");
    messages = detail.messages.map(dtoToMessage);
  }
  const url = URL.createObjectURL(
    new Blob([conversationMarkdown(conv.title, messages)], {
      type: "text/markdown;charset=utf-8",
    }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = exportFilename(conv.title);
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
