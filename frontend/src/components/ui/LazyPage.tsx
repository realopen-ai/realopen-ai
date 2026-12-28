import { lazy, Suspense, type ComponentType } from "react";
import { useT } from "@/store/settingsStore";

function PageLoader() {
  const t = useT();
  return (
    <div
      role="status"
      className="flex h-full min-h-64 w-full items-center justify-center bg-background"
    >
      <div className="h-6 w-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />
      <span className="sr-only">{t("learn.loading")}</span>
    </div>
  );
}

/** A page whose code is only loaded when it is opened. */
export function lazyPage<Props extends object>(
  load: () => Promise<ComponentType<Props>>,
): ComponentType<Props> {
  const Page = lazy(async () => ({
    default: (await load()) as ComponentType<object>,
  }));
  return function LazyPage(props: Props) {
    return (
      <Suspense fallback={<PageLoader />}>
        <Page {...props} />
      </Suspense>
    );
  };
}
