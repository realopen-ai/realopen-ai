/** App-owned dialogs only: browser alert/confirm popups are forbidden in UI code. */
export interface Confirmation {
  id: number;
  message: string;
  confirmLabel?: string;
  title?: string;
  danger?: boolean;
}
export class DialogRequests {
  private requests: (Confirmation & { resolve: (value: boolean) => void })[] =
    [];
  private listeners = new Set<() => void>();
  private serial = 0;
  snapshot = () => this.requests[0] ?? null;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private emit() {
    for (const listener of this.listeners) listener();
  }
  ask(
    message: string,
    options: Omit<Confirmation, "id" | "message"> = {},
  ): Promise<boolean> {
    return new Promise((resolve) => {
      this.requests = [
        ...this.requests,
        { ...options, id: ++this.serial, message, resolve },
      ];
      this.emit();
    });
  }
  answer(id: number, value: boolean) {
    const first = this.requests[0];
    if (!first || first.id !== id) return;
    this.requests = this.requests.slice(1);
    first.resolve(value);
    this.emit();
  }
  dismissAll() {
    const pending = this.requests;
    this.requests = [];
    pending.forEach((request) => request.resolve(false));
    this.emit();
  }
}
export const appDialogs = new DialogRequests();
export const confirmDialog = (
  message: string,
  options?: Omit<Confirmation, "id" | "message">,
) => appDialogs.ask(message, options);
