import { useEffect } from "react";
import { audioQueue, isAudioPending } from "./audioQueue";
import { isPending, studioQueue } from "./imageQueue";
import { hasUnsavedWork } from "./unsavedWork";

/** Queues and unsaved edits live in this tab: ask before a reload drops them. */
export function useLeaveGuard() {
  useEffect(() => {
    const listener = (event: BeforeUnloadEvent) => {
      if (
        !hasUnsavedWork() &&
        !studioQueue.snapshot().some(isPending) &&
        !audioQueue.snapshot().some(isAudioPending)
      )
        return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, []);
}
