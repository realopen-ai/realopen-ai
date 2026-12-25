import { errorText } from "@/lib/errorText";
import { useT } from "@/store/settingsStore";

/** A list that could not be loaded, so it is not taken for an empty one. */
export function LoadError({
  error,
  onRetry,
}: {
  error: string;
  onRetry: () => void;
}) {
  const t = useT();
  return (
    <div
      role="alert"
      className="my-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/25 bg-danger/5 px-4 py-3 text-[13px] text-danger"
    >
      {errorText(error)}
      <button
        type="button"
        onClick={onRetry}
        className="font-medium underline underline-offset-4"
      >
        {t("common.retry")}
      </button>
    </div>
  );
}
