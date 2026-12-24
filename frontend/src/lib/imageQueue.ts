import { studioScheduler } from "./studioScheduler.ts";
import {
  imagesClient,
  type GenerationInput,
  type ImageEvent,
  type ImageGeneration,
} from "../api/imagesClient.ts";

export type QueueState =
  "waiting" | "running" | "cancelling" | "completed" | "failed" | "cancelled";
export interface ImageJob {
  id: string;
  prompt: string;
  state: QueueState;
  input?: GenerationInput;
  result?: ImageGeneration;
  message: string;
  done: number;
  total: number;
  started?: number;
}
type Generate = typeof imagesClient.generate;
export const QUEUE_LIMIT = 12;
export const isPending = (job: ImageJob) =>
  ["waiting", "running", "cancelling"].includes(job.state);

/** Session queue: only one request is in flight, including during cancellation. */
export class ImageQueue {
  private jobs: ImageJob[] = [];
  private listeners = new Set<() => void>();
  private active: { id: string; controller: AbortController } | null = null;
  private serial = 0;
  private generate: Generate;
  constructor(
    generate: Generate = (input, onEvent, signal) => {
      onEvent({
        event: "status",
        message: "Waiting for the Studio generation slot",
      });
      return studioScheduler.run(
        () => imagesClient.generate(input, onEvent, signal),
        signal,
      );
    },
  ) {
    this.generate = generate;
  }
  snapshot = () => this.jobs;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private publish() {
    for (const listener of this.listeners) listener();
  }
  private update(id: string, patch: Partial<ImageJob>) {
    this.jobs = this.jobs.map((job) =>
      job.id === id ? { ...job, ...patch } : job,
    );
    this.publish();
  }
  enqueue(input: GenerationInput, count = 1) {
    if (!Number.isInteger(count) || count < 1 || count > 4)
      throw new Error("Choose 1–4 images.");
    if (this.jobs.filter(isPending).length + count > QUEUE_LIMIT)
      throw new Error("The queue is full. Wait for an image to finish.");
    // Clone the upload once per batch; immutable strings can be shared across jobs.
    const captured = structuredClone(input);
    // Atomic admission and independent seeds, including wraparound at uint32 max.
    const batch = Array.from({ length: count }, (_, index): ImageJob => ({
      id: `image-job-${++this.serial}`,
      prompt: input.prompt,
      input: {
        ...captured,
        options: { ...captured.options },
        ...(captured.references
          ? { references: captured.references.map((ref) => ({ ...ref })) }
          : {}),
        seed: input.seed === null ? null : (input.seed + index) % 4294967296,
      },
      state: "waiting",
      message: "",
      done: 0,
      total: 0,
    }));
    this.jobs = [...this.jobs, ...batch];
    this.publish();
    void this.pump();
  }
  cancel(id: string) {
    const job = this.jobs.find((job) => job.id === id);
    if (!job || !isPending(job)) return;
    if (this.active?.id === id) {
      this.update(id, { state: "cancelling" });
      this.active.controller.abort();
    } else this.update(id, { state: "cancelled", input: undefined });
  }
  /** Put a failed image back at the end of the queue with the same settings. */
  retry(id: string) {
    const job = this.jobs.find((job) => job.id === id);
    if (job?.state !== "failed" || !job.input) return;
    if (this.jobs.filter(isPending).length >= QUEUE_LIMIT) return;
    this.jobs = [
      ...this.jobs.filter((job) => job.id !== id),
      {
        id: `image-job-${++this.serial}`,
        prompt: job.prompt,
        input: job.input,
        state: "waiting",
        message: "",
        done: 0,
        total: 0,
      },
    ];
    this.publish();
    void this.pump();
  }
  clearFinished() {
    this.jobs = this.jobs.filter(isPending);
    this.publish();
  }
  private async pump() {
    if (this.active) return;
    const job = this.jobs.find((job) => job.state === "waiting");
    if (!job?.input) return;
    const controller = new AbortController();
    this.active = { id: job.id, controller };
    this.update(job.id, { state: "running", started: Date.now() });
    try {
      const result = await this.generate(
        job.input,
        (event: ImageEvent) => {
          if (controller.signal.aborted) return;
          if (event.event === "status")
            this.update(job.id, {
              message: event.message || "",
              done: 0,
              total: 0,
            });
          if (event.event === "progress")
            this.update(job.id, {
              message: event.stage || "",
              done: event.completed || 0,
              total: event.total || 0,
            });
        },
        controller.signal,
      );
      // A returned saved result remains useful even if cancellation raced delivery.
      this.update(job.id, { state: "completed", result, input: undefined });
    } catch (error) {
      this.update(job.id, {
        // A failed image keeps its settings so it can be tried again.
        ...(controller.signal.aborted
          ? { state: "cancelled", input: undefined }
          : { state: "failed" }),
        message:
          error instanceof Error ? error.message : "Image generation failed.",
      });
    } finally {
      this.active = null;
      // Bound session history and release large source/mask payloads after each job.
      const finished = this.jobs.filter((job) => !isPending(job));
      const remove = new Set(
        finished
          .slice(0, Math.max(0, finished.length - 24))
          .map((job) => job.id),
      );
      const retryable = new Set(
        finished
          .filter((job) => job.input)
          .slice(-QUEUE_LIMIT)
          .map((job) => job.id),
      );
      this.jobs = this.jobs
        .filter((job) => !remove.has(job.id))
        .map((job) =>
          job.input && !isPending(job) && !retryable.has(job.id)
            ? { ...job, input: undefined }
            : job,
        );
      this.publish();
      void this.pump();
    }
  }
}
export const studioQueue = new ImageQueue();
