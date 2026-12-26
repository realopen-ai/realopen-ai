import { useRef, useState, type RefObject } from "react";

type Opener = RefObject<HTMLElement | null>;

/** Put inside a window: runs before a field of the window takes the focus. */
export function RememberFocus({ opener }: { opener: Opener }) {
  useState(() => {
    const active = document.activeElement;
    opener.current = active instanceof HTMLElement ? active : null;
  });
  return null;
}

/** Give the focus back to what opened a window. Radix only knows its own triggers. */
export function useReturnFocus(onCloseAutoFocus?: (event: Event) => void) {
  const opener: Opener = useRef(null);
  return {
    opener,
    onCloseAutoFocus: (event: Event) => {
      onCloseAutoFocus?.(event);
      if (event.defaultPrevented) return;
      event.preventDefault();
      if (opener.current?.getClientRects().length) opener.current.focus();
    },
  };
}
