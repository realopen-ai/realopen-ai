import en from "./locales/en.json";

// Base schema (source of truth): the other languages must have the same keys.
type BaseTranslations = typeof en;

export type Language = "en" | "fr" | "ar";
export type TranslationKey = keyof typeof en;

/** English is always there, for texts that miss. The others load when used. */
const translations: { en: BaseTranslations } & Partial<
  Record<Language, BaseTranslations>
> = { en };

const loaders: Record<string, () => Promise<{ default: BaseTranslations }>> = {
  fr: () => import("./locales/fr.json"),
  ar: () => import("./locales/ar.json"),
};
const loading = new Map<string, Promise<void>>();
const listeners = new Set<() => void>();

/** Settles once a language can be shown. Without it, texts are in English. */
export function loadLanguage(language: Language): Promise<void> {
  const load = loaders[language];
  if (!load || translations[language]) return Promise.resolve();
  let request = loading.get(language);
  if (!request) {
    request = load()
      .then(
        (texts) => {
          translations[language] = texts.default;
          listeners.forEach((listener) => listener());
        },
        () => {}, // tried again with the next change of a setting
      )
      .finally(() => loading.delete(language));
    loading.set(language, request);
  }
  return request;
}

export function onLanguageLoaded(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The texts of a language, or of English until they are loaded. */
export function textsOf(language: Language): Record<string, string> {
  return translations[language] ?? translations.en;
}

export function translate(texts: Record<string, string>, key: string): string {
  return texts[key] ?? (translations.en as Record<string, string>)[key] ?? key;
}
