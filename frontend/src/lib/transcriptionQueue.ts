import {
  transcriptionClient,
  type Transcript,
} from "../api/transcriptionClient.ts";
let jobs: Transcript[] = [];
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let error = "";
const emit = () => listeners.forEach((fn) => fn());
export const transcriptPending = (job: Transcript) =>
  ["waiting", "running", "cancelling"].includes(job.state);
export const transcriptionQueue = {
  snapshot: () => jobs,
  error: () => error,
  subscribe(fn: () => void) {
    listeners.add(fn);
    if (listeners.size === 1) void transcriptionQueue.refresh();
    return () => {
      listeners.delete(fn);
      if (!listeners.size) {
        clearTimeout(timer);
        controller?.abort();
      }
    };
  },
  async refresh() {
    if (controller) return;
    clearTimeout(timer);
    controller = new AbortController();
    try {
      jobs = await transcriptionClient.history(controller.signal);
      error = "";
      emit();
    } catch (e) {
      if (!controller.signal.aborted) {
        error =
          e instanceof Error
            ? e.message
            : "Could not refresh transcription jobs.";
        jobs = [...jobs];
        emit();
      }
    } finally {
      controller = undefined;
      if (listeners.size)
        timer = setTimeout(() => void transcriptionQueue.refresh(), 1500);
    }
  },
};
