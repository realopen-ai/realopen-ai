import { Select } from "@/components/ui/select";
import { useMemo } from "react";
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
  disabled?: boolean;
  size?: "default" | "sm";
  className?: string;
}) {
  const t = useT();
  const language = useSettingsStore((s) => s.language);
  const options = useMemo(() => speechLanguageOptions(language), [language]);
  return (
    <Select
      aria-label={t("speechLanguage.label")}
      {...props}
      value={value}
      onValueChange={onValueChange}
      options={[
        {
          value: "app",
          label: t("speechLanguage.app", {
            language: speechLanguageName(language, language),
          }),
        },
        { value: "auto", label: t("speechLanguage.auto") },
        ...options.map(({ code, name }) => ({
          value: code,
          label: name,
          group: t("speechLanguage.all"),
        })),
      ]}
    />
  );
}
