import { create } from "zustand";
import { persist } from "zustand/middleware";

import { translations, type Language } from "@/i18n";
import type { SpeechLanguage } from "@/lib/speechLanguages";

export type { Language } from "@/i18n";
export type { TranslationKey } from "@/i18n";

export type Appearance = "system" | "dark" | "light";
export type Contrast = "medium" | "increased";
export type AccentColor =
  "gray" | "blue" | "green" | "yellow" | "pink" | "orange" | "purple" | "black";
export type FontSize = "14px" | "16px" | "18px";

interface SettingsState {
  // General
  appearance: Appearance;
  contrast: Contrast;
  accentColor: AccentColor;
  language: Language;
  /** Language the user speaks, for speech recognition. */
  speechLanguage: SpeechLanguage;
  fontSize: FontSize;

  // Notifications
  notifyDeepSearch: boolean;
  completionSound: boolean;
  browserCompletionNotifications: boolean;
  inAppCompletionNotifications: boolean;

  // Actions
  setAppearance: (v: Appearance) => void;
  setContrast: (v: Contrast) => void;
  setAccentColor: (v: AccentColor) => void;
  setLanguage: (v: Language) => void;
  setSpeechLanguage: (v: SpeechLanguage) => void;
  setFontSize: (v: FontSize) => void;
  setNotifyDeepSearch: (v: boolean) => void;
  setCompletionSound: (v: boolean) => void;
  setBrowserCompletionNotifications: (v: boolean) => void;
  setInAppCompletionNotifications: (v: boolean) => void;
}

// ─── Accent color → CSS values ──────────────────────────────────

interface AccentShade {
  primary: string;
  primaryForeground: string;
}

/**
 * Each accent has one shade per theme. Both reach a 4.5:1 contrast as text on
 * every surface, on their own 15% tint, and under their button label.
 */
export const accentColorMap: Record<
  AccentColor,
  { dark: AccentShade; light: AccentShade }
> = {
  gray: {
    dark: { primary: "#a1a1aa", primaryForeground: "#09090b" },
    light: { primary: "#52525b", primaryForeground: "#ffffff" },
  },
  blue: {
    dark: { primary: "#818cf8", primaryForeground: "#09090b" },
    light: { primary: "#4338ca", primaryForeground: "#ffffff" },
  },
  green: {
    dark: { primary: "#22c55e", primaryForeground: "#09090b" },
    light: { primary: "#166534", primaryForeground: "#ffffff" },
  },
  yellow: {
    dark: { primary: "#eab308", primaryForeground: "#09090b" },
    light: { primary: "#854d0e", primaryForeground: "#ffffff" },
  },
  pink: {
    dark: { primary: "#f472b6", primaryForeground: "#09090b" },
    light: { primary: "#a8124f", primaryForeground: "#ffffff" },
  },
  orange: {
    dark: { primary: "#f97316", primaryForeground: "#09090b" },
    light: { primary: "#9a3412", primaryForeground: "#ffffff" },
  },
  purple: {
    dark: { primary: "#c084fc", primaryForeground: "#09090b" },
    light: { primary: "#7e22ce", primaryForeground: "#ffffff" },
  },
  black: {
    dark: { primary: "#e5e5e5", primaryForeground: "#09090b" },
    light: { primary: "#18181b", primaryForeground: "#ffffff" },
  },
};

export function isDarkAppearance(appearance: Appearance): boolean {
  if (appearance !== "system") return appearance === "dark";
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

// ─── Font size options ──────────────────────────────────────────

export const fontSizeOptions: FontSize[] = ["14px", "16px", "18px"];

// ─── Store with persistence ─────────────────────────────────────

export const useSettingsStore = create<SettingsState>()(
  persist(
    (set) => ({
      appearance: "system",
      contrast: "medium",
      accentColor: "gray",
      language: "en",
      speechLanguage: "app",
      fontSize: "14px" as FontSize,
      notifyDeepSearch: true,
      completionSound: true,
      browserCompletionNotifications: true,
      inAppCompletionNotifications: true,

      setAppearance: (v) => set({ appearance: v }),
      setContrast: (v) => set({ contrast: v }),
      setAccentColor: (v) => set({ accentColor: v }),
      setLanguage: (v) => set({ language: v }),
      setSpeechLanguage: (v) => set({ speechLanguage: v }),
      setFontSize: (v) => set({ fontSize: v }),
      setNotifyDeepSearch: (v) => set({ notifyDeepSearch: v }),
      setCompletionSound: (v) => set({ completionSound: v }),
      setBrowserCompletionNotifications: (v) =>
        set({ browserCompletionNotifications: v }),
      setInAppCompletionNotifications: (v) =>
        set({ inAppCompletionNotifications: v }),
    }),
    {
      name: "realopen-ai-settings",
    },
  ),
);

/** Language code sent with speech, or "auto" to let the model detect it. */
export function spokenLanguage(
  choice: SpeechLanguage = useSettingsStore.getState().speechLanguage,
): string {
  return choice === "app" ? useSettingsStore.getState().language : choice;
}

// ─── Helper hooks ───────────────────────────────────────────────

/**
 * Interpolate {placeholders} in a translation string with the given params.
 * Example: interpolate("Hi {name}", { name: "Sam" }) -> "Hi Sam"
 */
function interpolate(
  template: string,
  params?: Record<string, string | number>,
): string {
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (_, key: string) =>
    key in params ? String(params[key]) : `{${key}}`,
  );
}

export function t(
  key: string,
  params?: Record<string, string | number>,
): string {
  const lang = useSettingsStore.getState().language as Language;
  // Cast to access the translations table with a string key — unknown keys
  // fall through to the key itself (same behavior as before).
  const table = translations[lang] as Record<string, string> | undefined;
  const template =
    table?.[key] ?? (translations.en as Record<string, string>)[key] ?? key;
  return interpolate(template, params);
}

/** Text the server sends in English, in the language of the interface. */
export function serverText(key: string, fallback: string): string {
  const text = t(key);
  return text === key ? fallback : text;
}

/** The reading direction of the interface, for components that set their own. */
export function useDirection(): "ltr" | "rtl" {
  return useSettingsStore((s) => s.language) === "ar" ? "rtl" : "ltr";
}

export function useT() {
  const language = useSettingsStore((s) => s.language) as Language;
  return (key: string, params?: Record<string, string | number>) => {
    const table = translations[language] as Record<string, string> | undefined;
    const template =
      table?.[key] ?? (translations.en as Record<string, string>)[key] ?? key;
    return interpolate(template, params);
  };
}
