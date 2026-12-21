/** Media transport state, shared by the styled controls and the waveform. */
export interface AudioMedia extends EventTarget {
  currentTime: number;
  readonly duration: number;
  readonly paused: boolean;
  readonly ended: boolean;
  readonly readyState: number;
  volume: number;
  muted: boolean;
  playbackRate: number;
  play(): Promise<void>;
  pause(): void;
}
export interface PlaybackState {
  current: number;
  duration: number;
  playing: boolean;
  waiting: boolean;
  volume: number;
  muted: boolean;
  rate: number;
  ready: boolean;
  failed: boolean;
}
const empty: PlaybackState = {
  current: 0,
  duration: 0,
  playing: false,
  waiting: false,
  volume: 1,
  muted: false,
  rate: 1,
  ready: false,
  failed: false,
};
export function audioTime(seconds: number) {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const whole = Math.floor(seconds);
  const minutes = Math.floor(whole / 60);
  return `${minutes}:${String(whole % 60).padStart(2, "0")}`;
}
export class AudioPlayback {
  private media: AudioMedia | null = null;
  private value = empty;
  private listeners = new Set<() => void>();
  private bindings: [string, EventListener][] = [];
  private epoch = 0;
  private durationHint = 0;
  private endTimer: ReturnType<typeof setTimeout> | null = null;
  private clearEndTimer() {
    if (this.endTimer !== null) clearTimeout(this.endTimer);
    this.endTimer = null;
  }
  private armRangeEnd(media: AudioMedia) {
    if (
      media.paused ||
      media.readyState < 2 ||
      (this.rangeStart === 0 && this.rangeEnd === null)
    )
      return;
    const { end } = this.bounds();
    const remaining = end - media.currentTime;
    if (
      !Number.isFinite(remaining) ||
      remaining <= 0 ||
      media.playbackRate <= 0
    )
      return;
    this.endTimer = setTimeout(
      () => {
        this.endTimer = null;
        if (this.media === media && !media.paused) this.sync();
      },
      Math.max(16, (remaining * 1000) / media.playbackRate),
    );
  }
  private pendingPosition: number | null = null;
  private boundaryPreview = false;
  private rangeStart = 0;
  private rangeEnd: number | null = null;
  private bounds() {
    const duration =
      this.media &&
      Number.isFinite(this.media.duration) &&
      this.media.duration > 0
        ? this.media.duration
        : this.durationHint;
    const start =
      duration > 0 ? Math.min(this.rangeStart, duration) : this.rangeStart;
    const end =
      this.rangeEnd === null
        ? duration
        : duration > 0
          ? Math.min(this.rangeEnd, duration)
          : this.rangeEnd;
    return { start, end: Math.max(start, end) };
  }
  setRange(start = 0, end: number | null = null, position?: number) {
    if (
      !Number.isFinite(start) ||
      start < 0 ||
      (position !== undefined && !Number.isFinite(position)) ||
      (end !== null && (!Number.isFinite(end) || end <= start))
    )
      return;
    this.rangeStart = start;
    this.rangeEnd = end;
    this.pendingPosition = position ?? start;
    this.boundaryPreview = position !== undefined;
    if (this.media) {
      this.media.pause();
      this.sync();
    }
  }
  snapshot = () => this.value;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private update(patch: Partial<PlaybackState>) {
    this.value = { ...this.value, ...patch };
    for (const listener of this.listeners) listener();
  }
  private sync = () => {
    this.clearEndTimer();
    const media = this.media;
    if (!media) return;
    if (media.readyState >= 1 && this.pendingPosition !== null) {
      const { start, end } = this.bounds();
      const position = this.pendingPosition;
      this.pendingPosition = null;
      media.currentTime = Math.min(end, Math.max(start, position));
    }
    if (
      media.readyState >= 1 &&
      (this.rangeStart > 0 || this.rangeEnd !== null)
    ) {
      const { start, end } = this.bounds();
      if (media.currentTime < start) media.currentTime = start;
      if (end > 0 && media.currentTime >= end) {
        if (media.currentTime !== end) media.currentTime = end;
        if (!media.paused) media.pause();
      }
    }
    this.update({
      current: Number.isFinite(media.currentTime) ? media.currentTime : 0,
      duration:
        Number.isFinite(media.duration) && media.duration > 0
          ? media.duration
          : this.durationHint,
      playing: !media.paused && !media.ended,
      ready: media.readyState >= 1,
      volume: media.volume,
      muted: media.muted,
      rate: media.playbackRate,
    });
    this.armRangeEnd(media);
  };
  attach(media: AudioMedia, durationHint = 0) {
    this.detach();
    this.media = media;
    this.rangeStart = 0;
    this.rangeEnd = null;
    this.pendingPosition = null;
    this.boundaryPreview = false;
    this.durationHint = Number.isFinite(durationHint)
      ? Math.max(0, durationHint)
      : 0;
    this.update({ ...empty, duration: this.durationHint });
    this.bindings = [
      ...[
        "loadedmetadata",
        "durationchange",
        "timeupdate",
        "volumechange",
        "ratechange",
      ].map((name) => [name, this.sync] as [string, EventListener]),
      ["play", () => this.sync()],
      [
        "playing",
        () => {
          this.sync();
          this.update({ waiting: false });
        },
      ],
      [
        "pause",
        () => {
          this.sync();
          this.update({ waiting: false });
        },
      ],
      [
        "ended",
        () => {
          this.sync();
          this.update({ playing: false, waiting: false });
        },
      ],
      ["waiting", () => this.update({ waiting: true })],
      [
        "error",
        () => this.update({ failed: true, playing: false, waiting: false }),
      ],
    ];
    for (const [name, listener] of this.bindings)
      media.addEventListener(name, listener);
    this.sync();
  }
  detach() {
    this.clearEndTimer();
    this.epoch++;
    if (this.media) {
      for (const [name, listener] of this.bindings)
        this.media.removeEventListener(name, listener);
      this.media.pause();
    }
    this.bindings = [];
    this.media = null;
  }
  async toggle() {
    const media = this.media;
    if (!media || this.value.failed) return;
    if (!media.paused || this.value.waiting) {
      this.epoch++;
      media.pause();
      this.update({ playing: false, waiting: false });
      return;
    }
    const epoch = ++this.epoch;
    const { start, end } = this.bounds();
    if (end > 0 && end <= start) return;
    if (
      media.ended ||
      this.boundaryPreview ||
      ((this.rangeStart > 0 || this.rangeEnd !== null) &&
        (media.currentTime < start || media.currentTime >= end))
    )
      this.seek(start);
    this.update({ waiting: true });
    try {
      await media.play();
      if (epoch === this.epoch) {
        this.sync();
        this.update({ waiting: false });
      }
    } catch (error) {
      if (epoch === this.epoch)
        this.update({
          failed: !(error instanceof Error && error.name === "AbortError"),
          playing: false,
          waiting: false,
        });
    }
  }
  seek(seconds: number) {
    if (!this.media || !this.value.ready || !Number.isFinite(seconds)) return;
    const { start, end } = this.bounds();
    this.boundaryPreview = false;
    this.pendingPosition = null;
    this.media.currentTime = Math.min(end, Math.max(start, seconds));
    this.sync();
  }
  skip(seconds: number) {
    const current = this.media?.currentTime;
    this.seek(
      (current !== undefined && Number.isFinite(current)
        ? current
        : this.value.current) + seconds,
    );
  }
  setVolume(volume: number) {
    if (!this.media || !Number.isFinite(volume)) return;
    this.media.volume = Math.max(0, Math.min(1, volume));
    this.media.muted = volume === 0;
    this.sync();
  }
  mute() {
    if (!this.media) return;
    this.media.muted = !this.media.muted;
    if (!this.media.muted && this.media.volume === 0) this.media.volume = 1;
    this.sync();
  }
  setRate(rate: number) {
    if (!this.media || ![0.5, 0.75, 1, 1.25, 1.5, 2].includes(rate)) return;
    this.media.playbackRate = rate;
    this.sync();
  }
}
