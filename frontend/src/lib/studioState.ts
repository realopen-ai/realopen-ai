import type {
  GenerationInput,
  ImageConfig,
  ImageModel,
  ImageOptions,
  ImageReference,
} from "../api/imagesClient";
export interface StudioDraft extends ImageOptions {
  referenceMode?: boolean;
  references?: ImageReference[];
  prompt: string;
  model: string;
  random: boolean;
  seed: string;
  imageMode: boolean;
  inpaint: boolean;
  maskGenerationId: string;
  strength: number;
  sourceGenerationId: string;
  sourceVariant: "original" | "source";
}
export const initialDraft: StudioDraft = {
  prompt: "",
  model: "",
  width: 768,
  height: 768,
  steps: 9,
  upscaler: "span",
  random: true,
  seed: "42",
  imageMode: false,
  inpaint: false,
  maskGenerationId: "",
  strength: 0.6,
  sourceGenerationId: "",
  sourceVariant: "original",
};
const finite = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v);
export function validOptions(v: ImageOptions, model: ImageModel): boolean {
  return (
    [v.width, v.height].every(
      (n) =>
        Number.isInteger(n) &&
        n >= model.min_dimension &&
        n <= model.max_dimension &&
        n % model.dimension_step === 0,
    ) &&
    v.width * v.height <= model.max_pixels &&
    Number.isInteger(v.steps) &&
    v.steps >= model.min_steps &&
    v.steps <= model.max_steps &&
    model.upscalers.includes(v.upscaler)
  );
}
export function normalizeDraft(
  value: unknown,
  config?: ImageConfig,
): StudioDraft {
  const v =
    value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  const d = { ...initialDraft };
  for (const key of [
    "prompt",
    "model",
    "seed",
    "sourceGenerationId",
    "maskGenerationId",
  ] as const)
    if (typeof v[key] === "string") d[key] = v[key];
  d.referenceMode = v.referenceMode === true;
  if (Array.isArray(v.references) && v.references.length <= 3) {
    const valid = v.references.every(
      (ref): ref is ImageReference =>
        !!ref &&
        typeof ref === "object" &&
        !ref.image &&
        typeof ref.generation_id === "string" &&
        /^[0-9a-f-]{36}$/i.test(ref.generation_id) &&
        (ref.reference_index === undefined ||
          (Number.isInteger(ref.reference_index) &&
            ref.reference_index >= 1 &&
            ref.reference_index <= 3)),
    );
    // Never drop a bad slot and silently renumber the remaining references.
    d.references = valid
      ? v.references.map((ref) => ({
          generation_id: ref.generation_id,
          ...(ref.reference_index
            ? { reference_index: ref.reference_index }
            : {}),
        }))
      : [];
  }
  d.prompt = d.prompt.slice(0, 4000);
  for (const key of ["random", "imageMode", "inpaint"] as const)
    if (typeof v[key] === "boolean") d[key] = v[key];
  for (const key of ["width", "height", "steps", "strength"] as const)
    if (finite(v[key])) d[key] = v[key];
  if (["none", "span", "realesrgan"].includes(String(v.upscaler)))
    d.upscaler = v.upscaler as ImageOptions["upscaler"];
  if (v.sourceVariant === "source") d.sourceVariant = "source";
  if (!/^\d+$/.test(d.seed) || Number(d.seed) > 4294967295)
    d.seed = initialDraft.seed;
  if (d.strength < 0.1 || d.strength > 1) d.strength = initialDraft.strength;
  if (config) {
    const model = d.model
      ? config.models.find((m) => m.id === d.model)
      : config.models[0];
    // Preserve an explicit selection when its backend is offline or unavailable.
    // Starting is blocked until that model reappears or the user selects another.
    if (!model && d.model) return d;
    if (model) {
      d.model = model.id;
      if (!validOptions(d, model)) Object.assign(d, model.defaults);
      d.referenceMode = d.referenceMode && !!model.multi_reference;
      d.imageMode = d.imageMode && !!model.img2img;
      d.inpaint = d.inpaint && d.imageMode && !!model.inpainting;
      if (Math.floor(d.steps * d.strength) < 1) d.strength = 1;
    } else {
      d.model = "";
      d.inpaint = false;
      d.imageMode = false;
    }
  }
  return d;
}
export function canStartImage(
  input: GenerationInput,
  config: ImageConfig | null,
  blocked: boolean,
): boolean {
  const model = config?.models.find((m) => m.id === input.model);
  if (
    blocked ||
    !config?.module_enabled ||
    !model?.installed ||
    model.available === false ||
    !validOptions(input.options, model) ||
    typeof input.prompt !== "string" ||
    !input.prompt.trim() ||
    input.prompt.length > 4000 ||
    (input.seed !== null &&
      (!Number.isInteger(input.seed) ||
        input.seed < 0 ||
        input.seed > 4294967295))
  )
    return false;
  if (input.references !== undefined) {
    if (
      !model.multi_reference ||
      !Array.isArray(input.references) ||
      input.references.length < 1 ||
      input.references.length > (model.max_references ?? 0)
    )
      return false;
    if (
      input.source_image ||
      input.source_generation_id ||
      input.mask_image ||
      input.mask_generation_id ||
      input.strength !== undefined
    )
      return false;
    if (
      !input.references.every(
        (ref) =>
          !!ref &&
          !!ref.image !== !!ref.generation_id &&
          (!ref.reference_index ||
            (!!ref.generation_id &&
              Number.isInteger(ref.reference_index) &&
              ref.reference_index >= 1 &&
              ref.reference_index <= 3)),
      )
    )
      return false;
  }
  const source = !!(input.source_image || input.source_generation_id);
  const mask = !!(input.mask_image || input.mask_generation_id);
  if (
    ("source_image" in input ||
      "source_generation_id" in input ||
      input.strength !== undefined) &&
    !source
  )
    return false;
  if (("mask_image" in input || "mask_generation_id" in input) && !mask)
    return false;
  if (
    (input.source_image && input.source_generation_id) ||
    (input.mask_image && input.mask_generation_id)
  )
    return false;
  if (mask && (!source || !model.inpainting)) return false;
  return (
    !source ||
    (!!model.img2img &&
      finite(input.strength) &&
      input.strength >= 0.1 &&
      input.strength <= 1 &&
      Math.floor(input.options.steps * input.strength) >= 1)
  );
}
export function dimensionPreset(
  model: ImageModel,
  kind: "square" | "portrait" | "landscape",
) {
  const { width, height } = model.defaults;
  const small = Math.min(width, height);
  let w =
    kind === "square"
      ? small
      : kind === "landscape"
        ? Math.max(
            width,
            height,
            Math.floor((small * 4) / 3 / model.dimension_step) *
              model.dimension_step,
          )
        : small;
  let h =
    kind === "square"
      ? small
      : kind === "portrait"
        ? Math.max(
            width,
            height,
            Math.floor((small * 4) / 3 / model.dimension_step) *
              model.dimension_step,
          )
        : small;
  w = Math.min(w, model.max_dimension);
  h = Math.min(h, model.max_dimension);
  while (w * h > model.max_pixels && Math.max(w, h) > model.min_dimension) {
    if (w >= h) w -= model.dimension_step;
    else h -= model.dimension_step;
  }
  return validOptions({ ...model.defaults, width: w, height: h }, model)
    ? { width: w, height: h }
    : { width, height };
}
