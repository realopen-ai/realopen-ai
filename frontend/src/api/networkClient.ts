/** Whether other devices of the network may open the app (Docker version). */
export interface NetworkAccess {
  /** False where it cannot be changed here, as in the native version. */
  available: boolean;
  open: boolean;
  addresses: string[];
  changing: boolean;
  error: string;
}

const path = "/api/network-access";

export async function getNetworkAccess(
  signal?: AbortSignal,
): Promise<NetworkAccess> {
  const response = await fetch(path, { signal });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export async function setNetworkAccess(open: boolean): Promise<void> {
  const response = await fetch(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ open }),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
}

/**
 * Wait until a change is done. The page's own server restarts meanwhile, so
 * unanswered requests are normal. Null when it does not come back.
 */
export async function networkAccessChanged(
  wanted: boolean,
  { tries = 40, pause = 1500, signal }: ChangeOptions = {},
): Promise<NetworkAccess | null> {
  for (let left = tries; left > 0 && !signal?.aborted; left--) {
    await new Promise((resolve) => setTimeout(resolve, pause));
    try {
      const state = await getNetworkAccess(AbortSignal.timeout(20_000));
      if (state.changing) continue;
      if (state.error || (state.available && state.open === wanted))
        return state;
    } catch {
      // Restarting.
    }
  }
  return null;
}

interface ChangeOptions {
  tries?: number;
  pause?: number;
  signal?: AbortSignal;
}
