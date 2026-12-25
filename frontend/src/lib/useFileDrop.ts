import { type RefObject, useEffect, useRef, useState } from "react";

/**
 * Takes files dropped anywhere on the page while *target* is in use, and tells
 * whether files are being dragged. Without this the browser would open the
 * file and leave the app.
 */
export function useFileDrop(
  target: RefObject<HTMLElement | null>,
  enabled: boolean,
  onFiles: (files: File[]) => void,
): boolean {
  const [dragging, setDragging] = useState(false);
  const latest = useRef({ enabled, onFiles });
  useEffect(() => {
    latest.current = { enabled, onFiles };
  });

  useEffect(() => {
    let timer = 0;
    const stop = () => {
      window.clearTimeout(timer);
      setDragging(false);
    };
    // The page may hold a hidden copy, or a dialog may cover it.
    const isMine = (event: DragEvent) =>
      !event.defaultPrevented &&
      !!event.dataTransfer?.types.includes("Files") &&
      !!target.current?.getClientRects().length &&
      !target.current.closest("[inert], [aria-hidden='true']");
    const over = (event: DragEvent) => {
      if (!isMine(event)) return;
      event.preventDefault();
      event.dataTransfer!.dropEffect = latest.current.enabled ? "copy" : "none";
      if (!latest.current.enabled) return;
      setDragging(true);
      // Browsers do not say reliably when the files leave the window, but
      // repeat this event for as long as they are over it.
      window.clearTimeout(timer);
      timer = window.setTimeout(stop, 700);
    };
    const drop = (event: DragEvent) => {
      if (!isMine(event)) return;
      event.preventDefault();
      stop();
      const files = Array.from(event.dataTransfer!.files);
      if (latest.current.enabled && files.length) latest.current.onFiles(files);
    };
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("dragover", over);
      window.removeEventListener("drop", drop);
    };
  }, [target]);

  return dragging && enabled;
}
