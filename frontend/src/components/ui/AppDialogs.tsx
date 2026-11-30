import { useEffect, useRef, useSyncExternalStore } from "react";
import { appDialogs } from "@/lib/appDialogs";
import { useT } from "@/store/settingsStore";
import { Button } from "./button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "./dialog";

export function AppDialogs() {
  const request = useSyncExternalStore(
    appDialogs.subscribe,
    appDialogs.snapshot,
  );
  const cancel = useRef<HTMLButtonElement>(null);
  const t = useT();
  useEffect(() => () => appDialogs.dismissAll(), []);
  return (
    <Dialog
      open={!!request}
      onOpenChange={(open) => {
        if (!open && request) appDialogs.answer(request.id, false);
      }}
    >
      {request && (
        <DialogContent
          key={request.id}
          role="alertdialog"
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            cancel.current?.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle className="text-base font-semibold">
              {request.title || t("dialogs.confirmTitle")}
            </DialogTitle>
            <DialogDescription className="whitespace-pre-wrap break-words text-sm leading-relaxed text-muted-foreground">
              {request.message}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              ref={cancel}
              type="button"
              variant="outline"
              onClick={() => appDialogs.answer(request.id, false)}
            >
              {t("dialogs.cancel")}
            </Button>
            <Button
              type="button"
              variant={request.danger ? "destructive" : "default"}
              onClick={() => appDialogs.answer(request.id, true)}
            >
              {request.confirmLabel || t("dialogs.confirmAction")}
            </Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}
