import { useEffect, useRef, useState } from "react";
import {
  getNetworkAccess,
  networkAccessChanged,
  setNetworkAccess,
  type NetworkAccess,
} from "@/api/networkClient";
import { SettingRow } from "@/components/brain/ToolsTab";
import { Switch } from "@/components/ui/primitives";
import { confirmDialog } from "@/lib/appDialogs";
import { useT } from "@/store/settingsStore";

const onThisComputer = () =>
  ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);

/** Lets phones and other computers of the network open the Docker version. */
export function NetworkAccessSetting() {
  const t = useT();
  const [access, setAccess] = useState<NetworkAccess | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const closed = useRef(new AbortController());

  useEffect(() => {
    const controller = new AbortController();
    closed.current = controller;
    // Without an answer there is nothing to switch, so nothing is shown.
    getNetworkAccess(controller.signal)
      .then(setAccess)
      .catch(() => {});
    return () => controller.abort();
  }, []);

  if (!access?.available) return null;

  const change = async (open: boolean) => {
    const leaving = !open && !onThisComputer();
    const agreed = await confirmDialog(
      t(
        open
          ? "settings.network.confirmOpen"
          : leaving
            ? "settings.network.confirmLeave"
            : "settings.network.confirmClose",
      ),
      {
        title: t(
          open ? "settings.network.openTitle" : "settings.network.closeTitle",
        ),
        confirmLabel: t(
          open ? "settings.network.open" : "settings.network.close",
        ),
        danger: open || leaving,
      },
    );
    if (!agreed) return;
    const { signal } = closed.current;
    setBusy(true);
    setError("");
    try {
      await setNetworkAccess(open);
      const state = await networkAccessChanged(open, { signal });
      if (signal.aborted) return;
      if (state) setAccess(state);
      if (!state || state.error) setError("settings.network.failed");
    } catch {
      if (!signal.aborted) setError("settings.network.failed");
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  };

  return (
    <div className="pb-3.5">
      <SettingRow
        label={t("settings.network")}
        help={t(
          access.open ? "settings.network.isOpen" : "settings.network.isClosed",
        )}
        className="pb-0"
      >
        <Switch
          checked={access.open}
          onChange={(open) => void change(open)}
          disabled={busy}
          label={t("settings.network")}
        />
      </SettingRow>
      {access.open && !busy && (
        <div className="mt-2 text-xs text-muted-foreground">
          {access.addresses.length > 0 ? (
            <>
              <p>{t("settings.network.address")}</p>
              {access.addresses.map((address) => (
                <p
                  key={address}
                  dir="ltr"
                  className="align-interface select-all font-mono text-[13px] text-foreground"
                >
                  {address}
                </p>
              ))}
            </>
          ) : (
            <p>{t("settings.network.noAddress")}</p>
          )}
        </div>
      )}
      {busy && (
        <p role="status" className="mt-2 text-xs text-muted-foreground">
          {t("settings.network.changing")}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 text-xs text-danger">
          {t(error)}
        </p>
      )}
    </div>
  );
}
