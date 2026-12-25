/** Models that index documents instead of answering, such as "bge-m3". */
export function isEmbeddingModel(model: { id: string; type?: string }) {
  return /embed|bert/i.test(`${model.type ?? ""} ${model.id}`);
}

export type ChatModelGroup = "chat" | "vision" | "other";

/** The models one can chat with, under the headings of the picker. */
export function chatModelGroups<T extends { id: string; type?: string }>(
  models: T[],
): [ChatModelGroup, T[]][] {
  const groups: Record<ChatModelGroup, T[]> = {
    chat: [],
    vision: [],
    other: [],
  };
  for (const model of models) {
    if (
      model.id.startsWith("diffusers:") ||
      model.type === "image" ||
      isEmbeddingModel(model)
    )
      continue;
    // Models found in Ollama carry the name of their family instead.
    const group =
      model.type === "chat" || model.type === "vision" ? model.type : "other";
    groups[group].push(model);
  }
  return (Object.entries(groups) as [ChatModelGroup, T[]][]).filter(
    ([, list]) => list.length > 0,
  );
}
