/** Share one inference slot across Studio media types to bound device memory. */
export class StudioScheduler {
  private tail: Promise<unknown> = Promise.resolve();
  run<T>(operation: () => Promise<T>, signal: AbortSignal): Promise<T> {
    let started = false;
    let cancelWaiting: (() => void) | undefined;
    const work = this.tail
      .catch(() => {})
      .then(() => {
        signal.throwIfAborted();
        started = true;
        signal.removeEventListener("abort", abort);
        return operation();
      });
    const abort = () => {
      if (!started) cancelWaiting?.();
    };
    // Even a cancelled caller leaves its slot in this chain, preserving order.
    this.tail = work;
    return new Promise<T>((resolve, reject) => {
      cancelWaiting = () =>
        reject(signal.reason ?? new DOMException("Aborted", "AbortError"));
      signal.addEventListener("abort", abort, { once: true });
      if (signal.aborted) abort();
      work
        .then(resolve, reject)
        .finally(() => signal.removeEventListener("abort", abort));
    });
  }
}
export const studioScheduler = new StudioScheduler();
