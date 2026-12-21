import type { Conversation, Message } from "@/store/chatStore";

export type TemporaryMessageTree = Record<string, Message>;

/** Merge the live stream into the in-memory tree before leaving its path. */
export function captureTemporaryTree(
  conversation: Conversation,
): TemporaryMessageTree {
  const tree = { ...conversation.temporaryMessageTree };
  let parent: string | null = null;
  const messages = conversation.messages.filter((m) => m.role !== "system");
  const leaf = messages[messages.length - 1]?.id;
  for (const message of messages) {
    tree[message.id] = {
      ...message,
      parentMessageId: parent,
      branchLeafMessageId: message.role === "user" ? leaf : undefined,
    };
    parent = message.id;
  }
  return tree;
}

function pathTo(tree: TemporaryMessageTree, leaf: string): Message[] {
  const path: Message[] = [];
  const visited = new Set<string>();
  let current: string | null | undefined = leaf;
  while (current) {
    if (visited.has(current) || !tree[current])
      throw new Error("Invalid temporary branch");
    visited.add(current);
    path.push(tree[current]);
    current = tree[current].parentMessageId;
  }
  return path.reverse();
}

function activate(tree: TemporaryMessageTree, leaf: string) {
  const path = pathTo(tree, leaf);
  for (const message of path) {
    if (message.role === "user")
      tree[message.id] = { ...message, branchLeafMessageId: leaf };
  }
  const nodes = Object.values(tree);
  const messages = path.map((message) => ({
    ...tree[message.id],
    promptVersions:
      message.role === "user"
        ? nodes
            .filter(
              (m) =>
                m.role === "user" &&
                m.parentMessageId === message.parentMessageId,
            )
            .map((m) => ({ id: m.id, content: m.content }))
        : undefined,
  }));
  return { messages, temporaryMessageTree: tree };
}

export function editTemporaryPrompt(
  conversation: Conversation,
  messageId: string,
  content: string,
  id: string,
  createdAt: number,
) {
  if (!content.trim() || content.length > 100000)
    throw new Error("Invalid message");
  const source = conversation.messages.find(
    (m) => m.id === messageId && m.role === "user",
  );
  if (!source || source.content === content)
    throw new Error("Message has not changed");
  const tree = captureTemporaryTree(conversation);
  const original = tree[messageId];
  tree[id] = {
    ...original,
    id,
    content,
    createdAt,
    completedAt: undefined,
    isStreaming: false,
    completionStatus: "completed",
    promptVersions: undefined,
    attachmentSourceMessageId:
      original.attachmentSourceMessageId ?? original.id,
    branchLeafMessageId: id,
  };
  return activate(tree, id);
}

export function selectTemporaryBranch(
  conversation: Conversation,
  messageId: string,
  targetId: string,
) {
  const tree = captureTemporaryTree(conversation);
  const source = conversation.messages.find(
    (m) => m.id === messageId && m.role === "user",
  );
  const target = tree[targetId];
  if (
    !source ||
    !target ||
    target.role !== "user" ||
    tree[source.id].parentMessageId !== target.parentMessageId
  )
    throw new Error("Prompt version not found");
  return activate(tree, target.branchLeafMessageId ?? target.id);
}

/** Parents precede children so an explicit save can validate and relink every branch. */
export function temporaryMessagesForSave(
  conversation: Conversation,
): Message[] {
  const tree = captureTemporaryTree(conversation);
  const ordered: Message[] = [];
  const visited = new Set<string>();
  const visiting = new Set<string>();
  const visit = (message: Message) => {
    if (visited.has(message.id)) return;
    if (visiting.has(message.id)) throw new Error("Invalid temporary branch");
    visiting.add(message.id);
    if (message.parentMessageId) {
      const parent = tree[message.parentMessageId];
      if (!parent) throw new Error("Missing temporary parent");
      visit(parent);
    }
    visiting.delete(message.id);
    visited.add(message.id);
    ordered.push(message);
  };
  Object.values(tree).forEach(visit);
  return ordered;
}
