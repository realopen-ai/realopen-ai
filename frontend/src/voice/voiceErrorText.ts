import { errorText } from "@/lib/errorText";
import { t } from "@/store/settingsStore";

const TEXTS: Record<string, string> = {
  mic_denied: "voice.error.micDenied",
  mic_unavailable: "voice.error.micUnavailable",
  mic_blocked: "voice.error.micBlocked",
  not_ready: "voice.error.notReady",
  connection_failed: "voice.error.connection",
  connection_closed: "voice.error.connection",
  ready_timeout: "voice.error.connection",
};

/** Why a voice call did not start or ended by itself. */
export function voiceErrorText(error: {
  code: string;
  message: string;
}): string {
  const key = TEXTS[error.code];
  return key
    ? t(key)
    : t("voice.error.default", { message: errorText(error.message) });
}
