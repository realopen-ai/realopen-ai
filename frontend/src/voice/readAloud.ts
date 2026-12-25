/** Configured voice first; browser speech is only a failure fallback. */
let activePlayer: ReadAloudPlayer | null = null;
export interface ReadingState {
  loading: boolean;
  paused: boolean;
  canSeek: boolean;
  speed: number;
}

interface Speech {
  blob: Blob;
  savedSpeed: number;
}

function post(path: string, text: string, signal: AbortSignal) {
  return fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    signal,
  });
}

/** Clean text in short parts, so that long answers start quickly. */
async function readingParts(
  text: string,
  signal: AbortSignal,
): Promise<string[]> {
  try {
    const response = await post("/api/voice/speech/parts", text, signal);
    const { parts } = await response.json();
    if (response.ok && Array.isArray(parts) && parts.length) return parts;
  } catch {
    // Read the text as it is.
  }
  return [text];
}

async function requestSpeech(
  text: string,
  signal: AbortSignal,
): Promise<Speech> {
  const response = await post("/api/voice/speech", text, signal);
  if (!response.ok) throw new Error("Speech unavailable");
  const blob = await response.blob();
  if (!blob.size) throw new Error("Empty speech audio");
  const speed = Number(response.headers.get("X-Playback-Speed"));
  return { blob, savedSpeed: [0.5, 1, 1.5, 2].includes(speed) ? speed : 1 };
}

export class ReadAloudPlayer {
  private controller: AbortController | null = null;
  private audio: HTMLAudioElement | null = null;
  private url: string | null = null;
  private utterance: SpeechSynthesisUtterance | null = null;
  private onDone: (() => void) | null = null;
  private onState: ((state: ReadingState) => void) | null = null;
  private state: ReadingState = {
    loading: true,
    paused: false,
    canSeek: false,
    speed: 1,
  };

  private update(patch: Partial<ReadingState>): void {
    this.state = { ...this.state, ...patch };
    this.onState?.(this.state);
  }

  seek(seconds: number): void {
    if (!this.audio || !Number.isFinite(this.audio.duration)) return;
    this.audio.currentTime = Math.max(
      0,
      Math.min(this.audio.duration, this.audio.currentTime + seconds),
    );
  }

  async togglePause(): Promise<void> {
    if (this.state.loading) return;
    if (this.state.paused) {
      if (this.audio) {
        try {
          await this.audio.play();
        } catch {
          this.stop();
          return;
        }
      } else window.speechSynthesis?.resume();
    } else if (this.audio) this.audio.pause();
    else window.speechSynthesis?.pause();
    if (this.controller) this.update({ paused: !this.state.paused });
  }

  setSpeed(speed: number): void {
    if (![1, 1.5, 2].includes(speed) || !this.audio) return;
    this.audio.playbackRate = speed;
    this.update({ speed });
  }

  private releaseAudio(): void {
    if (this.audio) {
      // Clearing the source must not count as a playback failure.
      this.audio.onended = this.audio.onerror = null;
      this.audio.pause();
      this.audio.src = "";
    }
    this.audio = null;
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = null;
  }

  stop(): void {
    this.controller?.abort();
    this.controller = null;
    this.releaseAudio();
    if (this.utterance) window.speechSynthesis?.cancel();
    this.utterance = null;
    this.onState = null;
    if (activePlayer === this) activePlayer = null;
    const onDone = this.onDone;
    this.onDone = null;
    onDone?.();
  }

  async play(
    text: string,
    onDone: () => void,
    onState?: (state: ReadingState) => void,
    options?: { localOnly?: boolean; onUnavailable?: () => void },
  ): Promise<void> {
    this.stop();
    activePlayer?.stop();
    activePlayer = this;
    this.onDone = onDone;
    this.onState = onState ?? null;
    this.update({ loading: true, paused: false, canSeek: false, speed: 1 });
    const controller = new AbortController();
    this.controller = controller;
    const finish = () => {
      if (controller.signal.aborted) return;
      this.stop();
    };
    const parts = await readingParts(text, controller.signal);
    if (controller.signal.aborted) return;
    let index = 0;
    let speed: number | null = null;
    let fallingBack = false;
    const fallback = () => {
      if (controller.signal.aborted || fallingBack) return;
      fallingBack = true;
      if (options?.localOnly) {
        options.onUnavailable?.();
        return finish();
      }
      this.releaseAudio();
      if (!("speechSynthesis" in window)) return finish();
      this.update({ loading: false, paused: false, canSeek: false, speed: 1 });
      window.speechSynthesis.cancel();
      // Continue with the part that failed, not from the beginning.
      const utterances = parts
        .slice(index)
        .map((part) => new SpeechSynthesisUtterance(part));
      utterances.forEach((utterance, position) => {
        if (position === utterances.length - 1) utterance.onend = finish;
        utterance.onerror = finish;
        this.utterance = utterance;
        window.speechSynthesis.speak(utterance);
      });
    };
    const load = (position: number) => {
      const speech = requestSpeech(parts[position], controller.signal);
      // The error is handled when this part's turn comes.
      speech.catch(() => {});
      return speech;
    };
    const playPart = async (speech: Promise<Speech>): Promise<void> => {
      try {
        const { blob, savedSpeed } = await speech;
        if (controller.signal.aborted) return;
        this.releaseAudio();
        this.url = URL.createObjectURL(blob);
        const audio = new Audio(this.url);
        this.audio = audio;
        speed ??= savedSpeed;
        audio.playbackRate = speed;
        audio.onloadedmetadata = () => {
          if (!controller.signal.aborted && !fallingBack)
            this.update({ canSeek: Number.isFinite(audio.duration) });
        };
        const next = index + 1 < parts.length ? load(index + 1) : null;
        audio.onended = () => {
          if (controller.signal.aborted || fallingBack) return;
          if (!next) return finish();
          index += 1;
          speed = audio.playbackRate;
          this.update({ loading: true, canSeek: false });
          void playPart(next);
        };
        audio.onerror = fallback;
        await audio.play();
        if (!controller.signal.aborted && !fallingBack)
          this.update({
            loading: false,
            canSeek: Number.isFinite(audio.duration),
            speed: audio.playbackRate,
          });
      } catch {
        fallback();
      }
    };
    await playPart(load(0));
  }
}
