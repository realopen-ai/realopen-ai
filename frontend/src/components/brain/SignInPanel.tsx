/** Signing in to a service in the browser, followed here until it ended. */

import { useEffect, useRef, useState } from "react";
import { Check, Copy, ExternalLink, Loader2 } from "lucide-react";
import {
  connectionsClient,
  type Connection,
  type SignIn,
} from "@/api/connectionsClient";
import { Button } from "@/components/ui/button";
import { errorText } from "@/lib/errorText";
import { copyText } from "@/lib/insecurePage";
import { useT } from "@/store/settingsStore";

const LOOK_AGAIN_MS = 1500;

export function SignInPanel({
  start,
  onDone,
  onCancel,
}: {
  start: () => Promise<SignIn>;
  onDone: (connection: Connection) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [attempt, setAttempt] = useState(0);
  const [signIn, setSignIn] = useState<SignIn | null>(null);
  const [opened, setOpened] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef({ start, onDone, t });
  useEffect(() => {
    latest.current = { start, onDone, t };
  });

  useEffect(() => {
    let over = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let id: string | null = null;
    const leave = () => {
      if (id) void connectionsClient.leaveSignIn(id).catch(() => {});
    };
    const fail = (cause: unknown) => {
      setSignIn(null);
      setError(errorText(cause, latest.current.t("connections.signInFailed")));
    };
    const look = async () => {
      let found;
      try {
        found = await connectionsClient.signInState(id!);
      } catch {
        found = null; // the app may be busy; the service is not asked again
      }
      if (over) return;
      if (found?.state === "done") {
        over = true;
        leave();
        latest.current.onDone(found.connection);
      } else if (found?.state === "failed") fail(found.error);
      else timer = setTimeout(() => void look(), LOOK_AGAIN_MS);
    };
    void (async () => {
      try {
        const started = await latest.current.start();
        id = started.id;
        if (over) return leave();
        setSignIn(started);
        void look();
      } catch (cause) {
        if (!over) fail(cause);
      }
    })();
    return () => {
      if (!over) leave();
      over = true;
      clearTimeout(timer);
    };
  }, [attempt]);

  return (
    <div
      aria-live="polite"
      className="flex flex-col gap-4 rounded-xl border border-border/60 p-4"
    >
      {error ? (
        <p role="alert" className="text-[13px] leading-relaxed text-danger">
          {error}
        </p>
      ) : (
        <div className="flex items-start gap-2.5 text-[13px] leading-relaxed text-muted-foreground">
          {(!signIn || opened) && (
            <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin" />
          )}
          <p>
            {signIn
              ? t(
                  opened
                    ? "connections.signInWaiting"
                    : signIn.code
                      ? "connections.signInCode"
                      : "connections.signInAt",
                  { site: signIn.site },
                )
              : t("connections.signInPreparing")}
          </p>
        </div>
      )}
      {signIn?.code && !error && (
        <div className="flex items-center justify-between gap-3 rounded-lg bg-surface-hover px-4 py-2.5">
          <code
            dir="ltr"
            className="select-all text-lg font-semibold tracking-[0.12em] text-foreground"
          >
            {signIn.code}
          </code>
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={() => void copyText(signIn.code!).then(setCopied)}
          >
            {copied ? <Check /> : <Copy />}
            {t(copied ? "common.copied" : "common.copy")}
          </Button>
        </div>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
          {t("workspace.cancel")}
        </Button>
        {error && (
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setError(null);
              setOpened(false);
              setCopied(false);
              setAttempt(attempt + 1);
            }}
          >
            {t("connections.signInRetry")}
          </Button>
        )}
        {signIn && !error && (
          <Button asChild size="sm" variant={opened ? "outline" : "default"}>
            <a
              href={signIn.open}
              target="_blank"
              rel="noopener"
              onClick={() => setOpened(true)}
            >
              <ExternalLink />
              {t(
                opened ? "connections.signInReopen" : "connections.signInOpen",
              )}
            </a>
          </Button>
        )}
      </div>
    </div>
  );
}
