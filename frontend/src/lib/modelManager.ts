/** Pure presentation helpers shared by the model manager and its tests. */
export function modelJobProgress(
  completed: number,
  total: number,
): number | null {
  return total > 0
    ? Math.min(100, Math.max(0, (completed / total) * 100))
    : null;
}
export function modelInstallName(
  catalog: string,
  model: string,
  variant: string,
): string {
  return catalog === "ollama"
    ? `${model}:${variant}`
    : `${model.replace(/\//g, "-").toLowerCase().slice(0, 120)}:${variant
        .replace(/[^a-zA-Z0-9_.-]/g, "-")
        .replace(/\.gguf$/i, "")
        .slice(-70)}`;
}
export function activeModelJob(status: string): boolean {
  return status === "queued" || status === "running";
}
