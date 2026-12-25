import { type RefObject, useEffect, useRef, useState } from "react";

/** Whether an event brings files that nothing else on the page takes. */
const hasFreeFiles = (event: DragEvent): boolean =>
  !event.defaultPrevented &&
  !!event.dataTransfer?.types.includes("Files") &&
  // A file button takes them itself.
  !(event.target instanceof HTMLInputElement && event.target.type === "file");

/**
 * Ignores files dropped where nothing takes them: the browser would open the
 * file and leave the app. Returns a function that ends this.
 */
export function ignoreStrayFiles(): () => void {
  // On the window, so after everything on the page.
  const ignore = (event: DragEvent) => {
    if (!hasFreeFiles(event)) return;
    event.preventDefault();
    event.dataTransfer!.dropEffect = "none";
  };
  window.addEventListener("dragover", ignore);
  window.addEventListener("drop", ignore);
  return () => {
    window.removeEventListener("dragover", ignore);
    window.removeEventListener("drop", ignore);
  };
}

/**
 * Takes files dropped anywhere on the page while *target* is in use, and tells
 * whether files are being dragged.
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
      latest.current.enabled &&
      hasFreeFiles(event) &&
      !!target.current?.getClientRects().length &&
      !target.current.closest("[inert], [aria-hidden='true']") &&
      // Windows such as Settings only say that they cover what is outside.
      Array.from(document.querySelectorAll("[aria-modal='true']")).every(
        (window) =>
          window.contains(target.current) || target.current?.contains(window),
      );
    const over = (event: DragEvent) => {
      if (!isMine(event)) return;
      event.preventDefault();
      event.dataTransfer!.dropEffect = "copy";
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
      if (files.length) latest.current.onFiles(files);
    };
    document.addEventListener("dragover", over);
    document.addEventListener("drop", drop);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("dragover", over);
      document.removeEventListener("drop", drop);
    };
  }, [target]);

  return dragging && enabled;
}
