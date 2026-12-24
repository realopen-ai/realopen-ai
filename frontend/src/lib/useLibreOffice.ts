import { useEffect, useState } from "react";

import { isLibreOfficeInstalled, onLibreOfficeChange } from "@/api/depsClient";

/** Whether LibreOffice can render previews. Follows installs and removals. */
export function useLibreOffice(): boolean {
  const [installed, setInstalled] = useState(false);
  useEffect(() => {
    let mounted = true;
    const check = () =>
      void isLibreOfficeInstalled().then((value) => {
        if (mounted) setInstalled(value);
      });
    check();
    const stop = onLibreOfficeChange(check);
    return () => {
      mounted = false;
      stop();
    };
  }, []);
  return installed;
}
