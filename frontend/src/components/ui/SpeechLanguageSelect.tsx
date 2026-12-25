import { useMemo, type SelectHTMLAttributes } from "react";
import {
  speechLanguageName,
  speechLanguageOptions,
  type SpeechLanguage,
} from "@/lib/speechLanguages";
import { useSettingsStore, useT } from "@/store/settingsStore";

/** Language the user speaks, for calls, dictation and transcription. */
export function SpeechLanguageSelect({
  value,
  onValueChange,
  ...props
}: {
  value: SpeechLanguage;
  onValueChange: (value: SpeechLanguage) => void;
} & Omit<SelectHTMLAttributes<HTMLSelectElement>, "value" | "onChange">) {
  const t = useT();
  const language = useSettingsStore((s) => s.language);
  const options = useMemo(() => speechLanguageOptions(language), [language]);
  return (
    <select
      aria-label={t("speechLanguage.label")}
      {...props}
      value={value}
      onChange={(event) => onValueChange(event.target.value as SpeechLanguage)}
    >
      <option value="app">
        {t("speechLanguage.app", {
          language: speechLanguageName(language, language),
        })}
      </option>
      <option value="auto">{t("speechLanguage.auto")}</option>
      <optgroup label={t("speechLanguage.all")}>
        {options.map(({ code, name }) => (
          <option key={code} value={code}>
            {name}
          </option>
        ))}
      </optgroup>
    </select>
  );
}
