/** An action outside the app that needs the user's permission. */
export interface ToolApproval {
  /** Only while the question can be answered. */
  id?: string;
  service: string;
  action: string;
  /** Exactly what is sent, as text. */
  details: string;
  status: "waiting" | "once" | "always" | "denied" | "expired" | "unavailable";
}

export type ApprovalDecision = "once" | "always" | "denied";

/** False when the question is not open anymore. */
export async function answerApproval(
  id: string,
  decision: ApprovalDecision,
): Promise<boolean> {
  const response = await fetch(`/api/approvals/${encodeURIComponent(id)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision }),
  });
  if (response.status === 404) return false;
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return true;
}
