export interface GenerationModel {
  id: string;
  title: string;
  backend: string;
  installed: boolean;
  available: boolean;
  eligible: boolean;
  default: boolean;
  can_install: boolean;
  precision: string;
  steps: number | null;
  reason: string;
  evidence?: "local" | "public";
}
export interface GenerationGroup {
  kind: "image" | "video";
  module: "image_generation" | "video_generation";
  enabled: boolean;
  error: string | null;
  models: GenerationModel[];
}
export function parseGenerationModels(value: unknown): GenerationGroup[] {
  const data = value as { groups: GenerationGroup[] };
  if (
    !data ||
    !Array.isArray(data.groups) ||
    data.groups.length !== 2 ||
    new Set(data.groups.map((g) => g.kind)).size !== 2 ||
    data.groups.some(
      (group) =>
        !["image", "video"].includes(group.kind) ||
        group.module !== `${group.kind}_generation` ||
        typeof group.enabled !== "boolean" ||
        !(group.error === null || typeof group.error === "string") ||
        !Array.isArray(group.models) ||
        group.models.some(
          (model) =>
            !model ||
            [model.id, model.title, model.backend, model.precision].some(
              (v) => typeof v !== "string" || !v,
            ) ||
            typeof model.reason !== "string" ||
            [
              model.installed,
              model.available,
              model.eligible,
              model.default,
              model.can_install,
            ].some((v) => typeof v !== "boolean") ||
            !(
              model.steps === null ||
              (Number.isSafeInteger(model.steps) && model.steps > 0)
            ) ||
            (model.evidence !== undefined &&
              !["local", "public"].includes(model.evidence)),
        ),
    )
  )
    throw new Error("Invalid generation model inventory.");
  return data.groups;
}
export async function fetchGenerationModels(signal?: AbortSignal) {
  const response = await fetch("/api/model-manager/generation", { signal });
  if (!response.ok) throw new Error("Could not load generation models.");
  return parseGenerationModels(await response.json());
}
