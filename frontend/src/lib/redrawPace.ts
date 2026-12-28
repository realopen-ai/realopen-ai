import { useEffect, useLayoutEffect, useRef, useState } from "react";

const MIN_DELAY_MS = 50;
const MAX_DELAY_MS = 1000;

/**
 * How long to wait before drawing again what took `cost` ms to draw: about a
 * sixth of the time goes to drawing, however long the text or slow the computer.
 */
export function redrawDelay(cost: number): number {
  return Math.min(MAX_DELAY_MS, Math.max(MIN_DELAY_MS, cost * 5));
}

/** `text`, but while it is still growing only as often as it can be drawn. */
export function usePacedText(text: string, growing: boolean): string {
  const [shown, setShown] = useState(text);
  const latest = useRef(text);
  latest.current = text;
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const cost = useRef(0);

  const started = performance.now();
  // Runs once what uses the text is drawn too.
  useLayoutEffect(() => {
    cost.current = performance.now() - started;
  }, [shown]);

  useEffect(() => {
    if (!growing || timer.current !== undefined || text === shown) return;
    timer.current = setTimeout(() => {
      timer.current = undefined;
      setShown(latest.current);
    }, redrawDelay(cost.current));
  }, [text, shown, growing]);

  useEffect(
    () => () => {
      clearTimeout(timer.current);
      timer.current = undefined;
    },
    [],
  );

  return growing ? shown : text;
}
