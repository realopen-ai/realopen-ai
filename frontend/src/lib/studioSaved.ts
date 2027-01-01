/** Studio drafts and presets, kept by the app so that every browser has them. */

export type SavedName =
  "image-draft" | "video-draft" | "speech-draft" | "converter-presets";
export interface Saved {
  value: unknown;
  /** Changes each time something is saved; null before the first time. */
  version: string | null;
}

const path = (name: SavedName) => `/api/studio/saved/${name}`;
const versionKey = (name: SavedName) => `studio-saved-${name}`;

async function answer(response: Response) {
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

export async function fetchSaved(name: SavedName): Promise<Saved> {
  return answer(await fetch(path(name)));
}

export async function putSaved(name: SavedName, value: unknown) {
  const { version } = await answer(
    await fetch(path(name), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ value }),
      keepalive: true, // also when the page closes
    }),
  );
  rememberVersion(name, version);
}

/** The version this browser had last, or null when it never had one. */
export function knownVersion(name: SavedName): string | null {
  try {
    return localStorage.getItem(versionKey(name));
  } catch {
    return null;
  }
}

export function rememberVersion(name: SavedName, version: string | null) {
  try {
    if (version) localStorage.setItem(versionKey(name), version);
    else localStorage.removeItem(versionKey(name));
  } catch {
    // Without storage every visit starts with what the app has.
  }
}

/**
 * One open draft. It starts with the newest one of any browser, unless the user
 * already types, and every change is saved a moment later.
 */
export class DraftLink<T> {
  private name: SavedName;
  private textOf: (draft: T) => string;
  private current: T;
  private synced: string | null = null;
  private ready = false;
  private closed = false;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private wait: number;

  constructor(
    name: SavedName,
    draft: T,
    textOf: (draft: T) => string,
    wait = 1000,
  ) {
    this.name = name;
    this.current = draft;
    this.textOf = textOf;
    this.wait = wait;
  }

  async open(apply: (saved: unknown) => void) {
    const start = this.textOf(this.current);
    let saved: Saved;
    try {
      saved = await fetchSaved(this.name);
    } catch {
      return; // the draft still counts in this browser
    }
    if (this.closed) return;
    const known = knownVersion(this.name);
    const typing = this.textOf(this.current) !== start;
    if (saved.version === null) {
      if (!this.textOf(this.current).trim())
        this.synced = JSON.stringify(this.current);
    } else if (saved.version === known) {
      this.synced = JSON.stringify(saved.value);
    } else {
      rememberVersion(this.name, saved.version);
      if (!typing) {
        this.synced = JSON.stringify(this.current);
        // A draft from before drafts were shared stays where it was written.
        if (known !== null || !start.trim()) {
          this.synced = JSON.stringify(saved.value);
          apply(saved.value);
          this.ready = true;
          return; // the applied draft arrives through change()
        }
      }
    }
    this.ready = true;
    this.change(this.current);
  }

  change(draft: T) {
    this.current = draft;
    clearTimeout(this.timer);
    this.timer = undefined;
    if (!this.ready || JSON.stringify(draft) === this.synced) return;
    this.timer = setTimeout(() => this.save(), this.wait);
  }

  close() {
    this.closed = true;
    if (this.timer !== undefined) this.save();
  }

  private save() {
    clearTimeout(this.timer);
    this.timer = undefined;
    const before = this.synced;
    this.synced = JSON.stringify(this.current);
    putSaved(this.name, this.current).catch(() => {
      this.synced = before; // the next change, or visit, saves it
    });
  }
}
