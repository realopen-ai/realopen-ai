import { automationsClient } from "@/api/automationsClient";
import { notifyResponseCompleted } from "@/lib/responseNotifications";
import { t } from "@/store/settingsStore";

const storageKey = "realopen-ai-notified-automation-findings";
const handled = new Set<string>();

function storedNotifications(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
    return Array.isArray(saved)
      ? saved.filter((id): id is string => typeof id === "string")
      : [];
  } catch {
    return [];
  }
}

export async function loadAutomationNotifications(signal: AbortSignal) {
  const notifications = await automationsClient
    .notifications(signal)
    .catch(() => []);
  if (signal.aborted) return;

  for (const id of storedNotifications()) handled.add(id);
  for (const {
    response_id,
    conversation_id,
    name,
    count,
  } of notifications.reverse()) {
    if (handled.has(response_id)) continue;
    handled.add(response_id);
    try {
      localStorage.setItem(
        storageKey,
        JSON.stringify([...handled].slice(-200)),
      );
    } catch {
      // Keep deduplicating in memory if storage is unavailable.
    }
    notifyResponseCompleted({
      conversationId: conversation_id,
      responseId: response_id,
      conversationTitle: name,
      origin: "text",
      responsePreview: t(
        count === 1 ? "automations.oneNewFinding" : "automations.newFindings",
        { count },
      ),
    });
  }
}
