/** Languages that speech recognition knows; same codes as the backend. */
export const speechLanguages = [
  "ar",
  "yue",
  "zh",
  "cs",
  "da",
  "nl",
  "en",
  "fil",
  "fi",
  "fr",
  "de",
  "el",
  "hi",
  "hu",
  "id",
  "it",
  "ja",
  "ko",
  "mk",
  "ms",
  "fa",
  "pl",
  "pt",
  "ro",
  "ru",
  "es",
  "sv",
  "th",
  "tr",
  "vi",
] as const;

/** "app" follows the language of the interface; "auto" lets the model detect. */
export type SpeechLanguage = "app" | "auto" | (typeof speechLanguages)[number];

/** Name of a language, written in the language of the interface. */
export function speechLanguageName(code: string, interfaceLanguage: string) {
  const name =
    new Intl.DisplayNames([interfaceLanguage], { type: "language" }).of(code) ??
    code;
  return name[0].toLocaleUpperCase(interfaceLanguage) + name.slice(1);
}

/** All languages in the alphabetical order of the interface. */
export function speechLanguageOptions(interfaceLanguage: string) {
  return speechLanguages
    .map((code) => ({
      code,
      name: speechLanguageName(code, interfaceLanguage),
    }))
    .sort((a, b) => a.name.localeCompare(b.name, interfaceLanguage));
}
