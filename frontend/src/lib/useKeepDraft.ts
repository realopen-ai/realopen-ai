import { useEffect } from "react";
import { unsavedForms } from "./unsavedWork";

/** Keep the unsaved content of a form while the user is elsewhere in the app. */
export function useKeepDraft(
  key: string,
  base: string,
  value: unknown,
  changed: boolean,
) {
  const content = JSON.stringify(value);
  useEffect(() => {
    if (changed) unsavedForms.set(key, { base, content });
    else unsavedForms.delete(key);
  }, [key, base, content, changed]);
}
