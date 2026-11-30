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
    const media = this.media;
    if (!media) return;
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
  };
  attach(media: AudioMedia, durationHint = 0) {
    this.detach();
    this.media = media;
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
    if (media.ended) this.seek(0);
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
    this.media.currentTime = Math.min(
      this.value.duration,
      Math.max(0, seconds),
    );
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
