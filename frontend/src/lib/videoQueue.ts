import { videoClient, type VideoJob } from "../api/videoClient.ts";
let jobs: VideoJob[] = [];
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
let error = "";
const emit = () => listeners.forEach((fn) => fn());
export const videoPending = (job: VideoJob) =>
  ["waiting", "running", "cancelling"].includes(job.state);
export const videoQueue = {
  snapshot: () => jobs,
  error: () => error,
  subscribe(fn: () => void) {
    listeners.add(fn);
    if (listeners.size === 1) void videoQueue.refresh();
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
      jobs = await videoClient.jobs(controller.signal);
      error = "";
      emit();
    } catch (e) {
      if (!controller.signal.aborted) {
        error =
          e instanceof Error ? e.message : "Could not refresh video jobs.";
        jobs = [...jobs];
        emit();
      }
    } finally {
      controller = undefined;
      if (listeners.size)
        timer = setTimeout(() => void videoQueue.refresh(), 1500);
    }
  },
};
