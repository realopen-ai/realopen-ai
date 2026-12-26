import { useEffect, useState } from "react";
import { SettingRow } from "@/components/brain/ToolsTab";
import { Switch } from "@/components/ui/primitives";
import { useT } from "@/store/settingsStore";

declare global {
  interface Window {
    /** Only in the window of the desktop app: see desktop/preload.js. */
    desktop?: {
      updates: (automatic?: boolean) => Promise<{ automatic: boolean } | null>;
    };
  }
}

/** Whether the installed app may look for a new version by itself. */
export function AppUpdatesSetting({ className }: { className?: string }) {
  const t = useT();
  const [automatic, setAutomatic] = useState<boolean | null>(null);

  const ask = (change?: boolean) =>
    window.desktop
      ?.updates(change)
      .then((answer) => setAutomatic(answer?.automatic ?? null))
      .catch(() => {});

  useEffect(() => {
    void ask();
  }, []);

  // In a browser, or around a project folder, there is nothing to choose.
  if (automatic === null) return null;

  return (
    <SettingRow
      label={t("settings.updates")}
      help={t("settings.updates.help")}
      className={className}
    >
      <Switch
        checked={automatic}
        onChange={(change) => void ask(change)}
        label={t("settings.updates")}
      />
    </SettingRow>
  );
}
