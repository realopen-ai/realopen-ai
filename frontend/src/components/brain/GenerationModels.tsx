import { jobText } from "@/lib/jobText";
import { errorText } from "@/lib/errorText";
import { useChatStore } from "@/store/chatStore";
import { useCallback, useEffect, useRef, useState } from "react";
import { Film, Image as ImageIcon, Loader2, Settings } from "lucide-react";
import { installModuleModels } from "@/api/client";
import {
  fetchGenerationModels,
  type GenerationGroup,
  type GenerationModel,
} from "@/api/generationModelsClient";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

export function GenerationModels({
  revision,
  onInstalled,
}: {
  revision: number;
  onInstalled: () => void;
}) {
  const t = useT();
  const loadError = t("models.generation.loadError");
  const [groups, setGroups] = useState<GenerationGroup[] | null>(null);
  const [error, setError] = useState("");
  const [installing, setInstalling] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const installer = useRef<AbortController | null>(null);
  const live = useRef(true);
  const loadVersion = useRef(0);
  const moduleState = useChatStore((state) =>
    state.modules
      .filter(
        (module) =>
          module.name === "image_generation" ||
          module.name === "video_generation",
      )
      .map(
        (module) =>
          `${module.name}:${module.enabled}:${module.models_downloaded}`,
      )
      .join("|"),
  );
  const load = useCallback(async (signal?: AbortSignal) => {
    const version = ++loadVersion.current;
    const next = await fetchGenerationModels(signal);
    if (live.current && !signal?.aborted && version === loadVersion.current) {
      setGroups(next);
    }
  }, []);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      installer.current?.abort();
    };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    void load(controller.signal).catch(() => {
      if (!controller.signal.aborted) setError(loadError);
    });
    return () => controller.abort();
  }, [load, revision, loadError, moduleState]);

  async function install(group: GenerationGroup, model: GenerationModel) {
    const controller = new AbortController();
    installer.current = controller;
    setInstalling(model.id);
    setError("");
    setStatus(t("models.generation.installing"));
    let failed = false,
      done = false;
    try {
      const ok = await installModuleModels(
        group.module,
        (event) => {
          if (!live.current || controller.signal.aborted) return;
          if (
            event.event === "pull_error" ||
            event.event === "install_cancelled"
          ) {
            failed = true;
            setError(t("models.generation.installError"));
          } else if (event.event === "pull_done" && event.model === model.id)
            done = true;
          else if (
            event.event === "pull_status" &&
            typeof event.status === "string"
          )
            setStatus(jobText(event.status));
        },
        controller.signal,
        model.id,
      );
      if (!live.current) return;
      if (controller.signal.aborted)
        setStatus(t("models.generation.cancelled"));
      else if (!ok || failed || !done) {
        setError(t("models.generation.installError"));
        setStatus("");
      } else {
        setStatus("");
        onInstalled();
      }
      await load();
    } catch {
      if (live.current) setError(t("models.generation.loadError"));
    } finally {
      if (live.current) setInstalling(null);
      installer.current = null;
    }
  }

  return (
    <section className="space-y-3" aria-label={t("models.generation.title")}>
      <div>
        <h3 className="text-sm font-medium">{t("models.generation.title")}</h3>
        <p className="mt-1 text-xs text-muted-foreground">
          {t("models.generation.description")}
        </p>
      </div>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      {!groups && !error && (
        <div role="status" className="space-y-3">
          <span className="sr-only">{t("models.generation.loading")}</span>
          {[0, 1].map((index) => (
            <div
              key={index}
              aria-hidden="true"
              className="h-30 rounded-xl border border-border bg-card motion-safe:animate-pulse"
            />
          ))}
        </div>
      )}
      {groups?.map((group) => (
        <div key={group.kind} className="rounded-xl border border-border">
          <div className="flex flex-wrap items-center gap-2 px-4 py-3">
            {group.kind === "image" ? (
              <ImageIcon className="h-4 w-4 text-muted-foreground" />
            ) : (
              <Film className="h-4 w-4 text-muted-foreground" />
            )}
            <h4 className="text-sm font-medium">
              {t(`models.generation.${group.kind}`)}
            </h4>
            {!group.enabled && (
              <span className="text-xs text-muted-foreground">
                {t("models.generation.disabled")}
              </span>
            )}
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="ms-auto"
              onClick={() =>
                window.dispatchEvent(
                  new CustomEvent("realopen-open-settings", {
                    detail: "modules",
                  }),
                )
              }
            >
              <Settings />
              {t("models.generation.settings")}
            </Button>
          </div>
          {group.error && (
            <p role="status" className="px-4 pb-3 text-xs text-warning">
              {errorText(group.error)}
            </p>
          )}
          {!group.models.length && (
            <p className="px-4 pb-3 text-xs text-muted-foreground">
              {t("models.generation.unsupported")}
            </p>
          )}
          {group.models.map((model) => (
            <article
              key={model.id}
              className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3"
            >
              <div className="min-w-0 flex-1 basis-52">
                <p className="break-words text-sm">
                  {model.title}
                  {model.default && (
                    <span className="ms-2 text-[11px] text-muted-foreground">
                      {t("settings.ai.models.default")}
                    </span>
                  )}
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {model.backend.toUpperCase()} · {model.precision}
                  {model.steps
                    ? ` · ${t("models.generation.steps", { count: model.steps })}`
                    : ""}
                </p>
                {model.reason && (
                  <p className="mt-1 break-words text-xs text-muted-foreground">
                    {jobText(model.reason)}
                  </p>
                )}
                {model.evidence === "public" && (
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    {t("models.generation.publicEvidence")}
                  </p>
                )}
                {installing === model.id && (
                  <p
                    role="status"
                    className="mt-2 break-words text-xs text-muted-foreground"
                  >
                    {status}
                  </p>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {installing === model.id ? (
                  <>
                    <Loader2
                      aria-hidden="true"
                      className="h-4 w-4 animate-spin"
                    />
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => installer.current?.abort()}
                    >
                      {t("models.cancel")}
                    </Button>
                  </>
                ) : (
                  <>
                    <span
                      className={`text-xs ${model.available ? "text-success" : "text-muted-foreground"}`}
                    >
                      {t(
                        model.available
                          ? "models.generation.ready"
                          : model.installed
                            ? "models.installed"
                            : "models.generation.notInstalled",
                      )}
                    </span>
                    {model.can_install && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={installing !== null}
                        aria-label={`${t("models.lens.install")} ${model.title}`}
                        onClick={() => void install(group, model)}
                      >
                        {t("models.lens.install")}
                      </Button>
                    )}
                  </>
                )}
              </div>
            </article>
          ))}
        </div>
      ))}
      {!installing && status && (
        <p role="status" className="text-xs text-muted-foreground">
          {status}
        </p>
      )}
    </section>
  );
}
