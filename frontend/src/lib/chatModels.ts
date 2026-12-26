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
  // A profile names the same model again for work in the background.
  const listed = new Set<string>();
  for (const model of models) {
    if (
      listed.has(model.id) ||
      model.id.startsWith("diffusers:") ||
      model.type === "image" ||
      isEmbeddingModel(model)
    )
      continue;
    listed.add(model.id);
    // Models found in Ollama carry the name of their family instead.
    const group =
      model.type === "chat" || model.type === "vision" ? model.type : "other";
    groups[group].push(model);
  }
  return (Object.entries(groups) as [ChatModelGroup, T[]][]).filter(
    ([, list]) => list.length > 0,
  );
}
