import {
  converterClient,
  compatible,
  requestOptions,
  type ConverterSource,
  type ConverterResult,
  type ConvertOptions,
  type MediaKind,
} from "../api/converterClient.ts";
import { studioScheduler, StudioScheduler } from "./studioScheduler.ts";
export const BATCH_LIMIT = 12;
export type BatchState =
  | "pending"
  | "uploading"
  | "ready"
  | "waiting"
  | "running"
  | "cancelling"
  | "completed"
  | "failed"
  | "cancelled";
export interface ConversionJob {
  id: string;
  file: File;
  state: BatchState;
  source?: ConverterSource;
  previewUrl?: string;
  options?: ConvertOptions;
  result?: ConverterResult;
  percent?: number | null;
  error?: string;
  invalid?: boolean;
  removing?: boolean;
}
export const isConversionPending = (job: ConversionJob) =>
  ["pending", "uploading", "waiting", "running", "cancelling"].includes(
    job.state,
  );
export class ConverterBatch {
  private jobs: ConversionJob[] = [];
  private listeners = new Set<() => void>();
  private active: { id: string; controller: AbortController } | null = null;
  private serial = 0;
  private disposed = false;
  private client: typeof converterClient;
  private scheduler: StudioScheduler;
  private urls: {
    create: (file: File) => string;
    revoke: (url: string) => void;
  };
  constructor(
    client = converterClient,
    scheduler: StudioScheduler = studioScheduler,
    urls = {
      create: (file: File) => URL.createObjectURL(file),
      revoke: (url: string) => URL.revokeObjectURL(url),
    },
  ) {
    this.client = client;
    this.scheduler = scheduler;
    this.urls = urls;
  }
  snapshot = () => this.jobs;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private emit() {
    for (const listener of this.listeners) listener();
  }
  private patch(id: string, value: Partial<ConversionJob>) {
    this.jobs = this.jobs.map((job) =>
      job.id === id ? { ...job, ...value } : job,
    );
    this.emit();
  }
  activate() {
    this.disposed = false;
    void this.pump();
  }
  add(files: File[], maxBytes: number) {
    if (files.length + this.jobs.length > BATCH_LIMIT)
      throw new Error(
        "A batch can contain up to 12 files. Remove a file before adding more.",
      );
    this.jobs = [
      ...this.jobs,
      ...files.map((file): ConversionJob => ({
        id: `conversion-${++this.serial}`,
        file,
        state: file.size > 0 && file.size <= maxBytes ? "pending" : "failed",
        ...(file.size > 0 && file.size <= maxBytes
          ? {}
          : { error: "Choose a non-empty file under 100 MiB.", invalid: true }),
      })),
    ];
    this.emit();
    void this.pump();
  }
  enqueue(id: string, options: ConvertOptions, kind: MediaKind) {
    const job = this.jobs.find((item) => item.id === id);
    if (
      !job?.source ||
      job.removing ||
      isConversionPending(job) ||
      !compatible(job.source, kind)
    )
      return;
    this.patch(id, {
      state: "waiting",
      options: requestOptions(options, job.source),
      result: undefined,
      error: undefined,
      percent: null,
    });
    void this.pump();
  }
  enqueueReady(options: ConvertOptions, kind: MediaKind) {
    // Snapshot the whole selection before starting work or notifying subscribers.
    this.jobs = this.jobs.map((job) =>
      job.state === "ready" &&
      !job.removing &&
      job.source &&
      compatible(job.source, kind)
        ? {
            ...job,
            state: "waiting",
            options: requestOptions(options, job.source),
            result: undefined,
            error: undefined,
            percent: null,
          }
        : job,
    );
    this.emit();
    void this.pump();
  }
  retry(id: string) {
    const job = this.jobs.find((item) => item.id === id);
    if (
      !job ||
      job.removing ||
      job.invalid ||
      !["failed", "cancelled"].includes(job.state)
    )
      return;
    const next: ConversionJob = {
      ...job,
      state: job.source ? (job.options ? "waiting" : "ready") : "pending",
      error: undefined,
      percent: null,
      previewUrl:
        job.previewUrl ||
        (job.source && !this.disposed ? this.urls.create(job.file) : undefined),
    };
    this.jobs = [...this.jobs.filter((item) => item.id !== id), next];
    this.emit();
    void this.pump();
  }
  cancel(id: string) {
    const job = this.jobs.find((item) => item.id === id);
    if (!job || !isConversionPending(job)) return;
    if (this.active?.id === id) {
      this.patch(id, { state: "cancelling" });
      this.active.controller.abort();
    } else this.patch(id, { state: "cancelled" });
  }
  cancelAll() {
    for (const job of this.jobs) this.cancel(job.id);
  }
  async remove(id: string) {
    if (this.active?.id === id)
      throw new Error(
        "Cancel this file and wait for it to stop before removing it.",
      );
    const job = this.jobs.find((item) => item.id === id);
    if (!job || job.removing) return;
    // Prevent a queued job from starting while its server files are being deleted.
    if (isConversionPending(job)) this.cancel(id);
    this.patch(id, { removing: true });
    try {
      if (job.source) await this.client.remove(job.source.id);
    } catch (reason) {
      this.patch(id, { removing: false });
      throw reason;
    }
    this.jobs = this.jobs.filter((item) => item.id !== id);
    if (job.previewUrl) this.urls.revoke(job.previewUrl);
    this.emit();
  }
  async clearFinished() {
    for (const job of this.jobs.filter((item) =>
      ["completed", "failed", "cancelled"].includes(item.state),
    )) {
      await this.remove(job.id);
    }
  }
  dispose() {
    this.disposed = true;
    this.cancelAll();
    for (const job of this.jobs)
      if (job.previewUrl) this.urls.revoke(job.previewUrl);
  }
  private async pump() {
    if (this.active || this.disposed) return;
    const job =
      this.jobs.find((item) => item.state === "waiting") ||
      this.jobs.find((item) => item.state === "pending");
    if (!job) return;
    const controller = new AbortController();
    this.active = { id: job.id, controller };
    try {
      if (job.state === "pending") {
        this.patch(job.id, { state: "uploading" });
        const source = await this.client.upload(job.file, controller.signal);
        if (controller.signal.aborted || this.disposed) {
          this.patch(job.id, { source, state: "cancelled" });
        } else
          this.patch(job.id, {
            source,
            state: "ready",
            previewUrl: this.urls.create(job.file),
          });
      } else if (job.source && job.options) {
        const result = await this.scheduler.run(() => {
          this.patch(job.id, { state: "running" });
          return this.client.convert(
            job.source!.id,
            job.options!,
            (event) => {
              if (!controller.signal.aborted && event.event === "progress")
                this.patch(job.id, { percent: event.percent ?? null });
            },
            controller.signal,
          );
        }, controller.signal);
        this.patch(job.id, { state: "completed", result, percent: 100 });
      }
    } catch (reason) {
      this.patch(job.id, {
        state: controller.signal.aborted ? "cancelled" : "failed",
        error: controller.signal.aborted
          ? undefined
          : reason instanceof Error
            ? reason.message
            : "Conversion failed.",
      });
    } finally {
      this.active = null;
      void this.pump();
    }
  }
}
