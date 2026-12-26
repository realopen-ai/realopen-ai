import { speechLanguages } from "./speechLanguages.ts";
import {
  accentColorMap,
  fontSizeOptions,
  useSettingsStore,
} from "../store/settingsStore.ts";

const path = "/api/interface-settings";
const SAVE_MS = 500;
const switches = [
  "notifyDeepSearch",
  "completionSound",
  "browserCompletionNotifications",
  "inAppCompletionNotifications",
];

const choices = new Map<string, readonly unknown[]>(
  Object.entries({
    appearance: ["system", "dark", "light"],
    contrast: ["medium", "increased"],
    accentColor: Object.keys(accentColorMap),
    language: ["en", "fr", "ar"],
    speechLanguage: ["app", "auto", ...speechLanguages],
    fontSize: fontSizeOptions,
    ...Object.fromEntries(switches.map((name) => [name, [true, false]])),
  }),
);

/** The saved choices this version knows; anything else keeps its default. */
export function knownChoices(saved: unknown): Record<string, unknown> {
  if (!saved || typeof saved !== "object") return {};
  return Object.fromEntries(
    Object.entries(saved).filter(([name, value]) =>
      choices.get(name)?.includes(value),
    ),
  );
}

const current = () => JSON.stringify(knownChoices(useSettingsStore.getState()));

function hasOwnSettings(): boolean {
  try {
    const name = useSettingsStore.persist.getOptions().name!;
    return window.localStorage.getItem(name) !== null;
  } catch {
    return false; // storage is off: start with the latest choices every time
  }
}

/**
 * Every browser keeps its own choices. The app remembers the latest ones too,
 * and a browser without any, such as the desktop window, starts with them.
 * Returns a function that ends it.
 */
export async function shareSettings(): Promise<() => void> {
  const own = hasOwnSettings();
  let known = current();
  let changed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const save = () =>
    fetch(path, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: known,
      keepalive: true,
    }).catch(() => {}); // the choice still counts in this browser

  const stop = useSettingsStore.subscribe(() => {
    const now = current();
    if (now === known) return;
    known = now;
    changed = true;
    clearTimeout(timer);
    timer = setTimeout(save, SAVE_MS);
  });

  try {
    const response = await fetch(path);
    if (!response.ok) return stop;
    const { settings } = await response.json();
    if (settings === null) {
      if (own && !changed) await save();
    } else if (!own && !changed) {
      const saved = knownChoices(settings);
      known = JSON.stringify(
        knownChoices({ ...useSettingsStore.getState(), ...saved }),
      );
      useSettingsStore.setState(saved);
    }
  } catch {
    // Without an answer the browser goes on with what it has.
  }
  return stop;
}
