import {
  audioClient,
  type AudioClip,
  type SpeechInput,
} from "../api/audioClient.ts";
import { StudioScheduler, studioScheduler } from "./studioScheduler.ts";
import type { QueueState } from "./imageQueue.ts";
export interface AudioJob {
  id: string;
  input: SpeechInput;
  state: QueueState;
  result?: AudioClip;
  error?: string;
}
export class AudioQueue {
  private generate: typeof audioClient.generate;
  private scheduler: StudioScheduler;
  constructor(generate = audioClient.generate, scheduler = studioScheduler) {
    this.generate = generate;
    this.scheduler = scheduler;
  }
  private jobs: AudioJob[] = [];
  private listeners = new Set<() => void>();
  private active: { id: string; controller: AbortController } | null = null;
  private serial = 0;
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
  private patch(id: string, value: Partial<AudioJob>) {
    this.jobs = this.jobs.map((job) =>
      job.id === id ? { ...job, ...value } : job,
    );
    this.emit();
  }
  enqueue(input: SpeechInput) {
    if (!input.text.trim() || input.text.length > 4000 || !input.voice)
      throw new Error("Choose a voice and enter up to 4,000 characters.");
    if (
      this.jobs.filter((job) =>
        ["waiting", "running", "cancelling"].includes(job.state),
      ).length >= 12
    )
      throw new Error("Audio queue is full.");
    this.jobs = [
      ...this.jobs,
      {
        id: `audio-job-${++this.serial}`,
        input: { ...input },
        state: "waiting",
      },
    ];
    this.emit();
    void this.pump();
  }
  cancel(id: string) {
    const job = this.jobs.find((value) => value.id === id);
    if (!job || !["waiting", "running", "cancelling"].includes(job.state))
      return;
    if (this.active?.id === id) {
      this.patch(id, { state: "cancelling" });
      this.active.controller.abort();
    } else this.patch(id, { state: "cancelled" });
  }
  clearFinished() {
    this.jobs = this.jobs.filter((job) =>
      ["waiting", "running", "cancelling"].includes(job.state),
    );
    this.emit();
  }
  private async pump() {
    if (this.active) return;
    const job = this.jobs.find((job) => job.state === "waiting");
    if (!job) return;
    const controller = new AbortController();
    this.active = { id: job.id, controller };
    try {
      const result = await this.scheduler.run(() => {
        this.patch(job.id, { state: "running" });
        return this.generate(job.input, controller.signal);
      }, controller.signal);
      this.patch(job.id, { state: "completed", result });
    } catch (error) {
      this.patch(job.id, {
        state: controller.signal.aborted ? "cancelled" : "failed",
        error:
          error instanceof Error ? error.message : "Audio generation failed.",
      });
    } finally {
      this.active = null;
      const finished = this.jobs.filter((job) =>
        ["completed", "failed", "cancelled"].includes(job.state),
      );
      const removed = new Set(
        finished
          .slice(0, Math.max(0, finished.length - 24))
          .map((job) => job.id),
      );
      this.jobs = this.jobs.filter((job) => !removed.has(job.id));
      this.emit();
      void this.pump();
    }
  }
}
export const audioQueue = new AudioQueue();
