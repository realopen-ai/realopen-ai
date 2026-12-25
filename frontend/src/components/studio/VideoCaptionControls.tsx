import { errorText } from "@/lib/errorText";
import { useEffect, useRef, useState } from "react";
import { Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  transcriptionClient,
  type Transcript,
} from "@/api/transcriptionClient";
import { videoClient } from "@/api/videoClient";
import {
  defaultCaptionStyle,
  parseCaptionCues,
  type VideoCaptions,
} from "@/lib/videoCaptions";
import { Select } from "@/components/ui/select";
import { useT } from "@/store/settingsStore";

export function VideoCaptionControls({
  value,
  duration,
  capabilities,
  disabled,
  onChange,
  onBusyChange,
}: {
  value: VideoCaptions | null;
  duration: number;
  capabilities?: { soft: boolean; burn: boolean };
  disabled: boolean;
  onChange: (value: VideoCaptions | null) => void;
  onBusyChange: (value: boolean) => void;
}) {
  const t = useT();
  const [jobs, setJobs] = useState<Transcript[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [source, setSource] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const request = useRef(new AbortController());
  useEffect(() => {
    request.current = new AbortController();
    return () => {
      request.current.abort();
      onBusyChange(false);
    };
  }, [onBusyChange]);
  useEffect(() => {
    if (!value) return;
    const controller = new AbortController();
    void transcriptionClient
      .history(controller.signal)
      .then((items) =>
        setJobs(
          items.filter((item) => item.state === "completed" && item.subtitles),
        ),
      )
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    return () => controller.abort();
  }, [value?.mode]);
  async function load(fn: () => Promise<unknown>, label: string) {
    if (!value) return;
    setLoading(true);
    onBusyChange(true);
    setError("");
    try {
      const cues = parseCaptionCues(await fn(), duration);
      if (!request.current.signal.aborted) {
        onChange({ ...value, cues });
        setName(label);
      }
    } catch (e) {
      if (!request.current.signal.aborted) setError(errorText(e));
    } finally {
      if (!request.current.signal.aborted) {
        setLoading(false);
        onBusyChange(false);
      }
    }
  }
  const field =
    "mt-1 w-full rounded-lg border border-border bg-background p-2 text-xs";
  const busy = disabled || loading;
  return (
    <section className="space-y-3 rounded-2xl border border-border/70 bg-card p-3.5">
      <label className="block text-xs">
        {t("videoCaptions.title")}
        <Select
          className="mt-1"
          value={value?.mode ?? "none"}
          disabled={busy}
          onValueChange={(mode) => {
            onChange(
              mode === "none"
                ? null
                : {
                    mode,
                    cues: value?.cues ?? [],
                    style: value?.style ?? defaultCaptionStyle,
                  },
            );
            setError("");
          }}
          options={[
            { value: "none", label: t("videoCaptions.none") },
            {
              value: "soft",
              label: t("videoCaptions.soft"),
              disabled: !capabilities?.soft,
            },
            {
              value: "burn",
              label: t("videoCaptions.burn"),
              disabled: !capabilities?.burn,
            },
          ]}
        />
      </label>
      {(!capabilities?.soft || !capabilities?.burn) && (
        <p className="text-[11px] text-muted-foreground">
          {t("videoCaptions.capabilityHelp")}
        </p>
      )}
      {value && (
        <>
          <label className="block text-xs">
            {t("videoCaptions.saved")}
            <Select
              className="mt-1"
              value={source}
              disabled={busy}
              onValueChange={(id) => {
                setSource(id);
                if (id)
                  void load(
                    async () =>
                      (
                        await transcriptionClient.get(
                          id,
                          request.current.signal,
                        )
                      ).cues,
                    jobs.find((j) => j.id === id)?.name ?? "",
                  );
              }}
              options={[
                { value: "", label: t("videoCaptions.choose") },
                ...jobs.map((job) => ({ value: job.id, label: job.name })),
              ]}
            />
          </label>
          <input
            ref={fileInput}
            type="file"
            accept=".srt,.vtt"
            className="hidden"
            disabled={busy}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (!file) return;
              if (file.size > 1024 ** 2) {
                setError(t("videoCaptions.uploadLimit"));
                return;
              }
              setSource("");
              void load(
                () => videoClient.importCaptions(file, request.current.signal),
                file.name,
              );
            }}
          />
          <Button
            size="xs"
            variant="outline"
            disabled={busy}
            onClick={() => fileInput.current?.click()}
          >
            <Upload />
            {t("videoCaptions.import")}
          </Button>
          <p
            role="status"
            className="truncate text-[11px] text-muted-foreground"
          >
            {loading
              ? t("videoCaptions.loading")
              : `${value.cues.length} ${t("videoCaptions.cues")}${name ? ` · ${name}` : ""}`}
          </p>
          {value.mode === "burn" ? (
            <div className="grid grid-cols-2 gap-3">
              <label className="text-xs">
                {t("videoCaptions.font")}
                <Select
                  className="mt-1"
                  value={value.style.font}
                  disabled={busy}
                  onValueChange={(font) =>
                    onChange({ ...value, style: { ...value.style, font } })
                  }
                  options={(["sans", "serif", "mono"] as const).map((font) => ({
                    value: font,
                    label: t(`videoCaptions.${font}`),
                  }))}
                />
              </label>
              <label className="text-xs">
                {t("videoCaptions.size")}
                <input
                  className={field}
                  type="number"
                  min={12}
                  max={72}
                  step={1}
                  value={value.style.size}
                  disabled={busy}
                  onChange={(event) => {
                    const size = event.target.valueAsNumber;
                    if (Number.isInteger(size) && size >= 12 && size <= 72)
                      onChange({ ...value, style: { ...value.style, size } });
                  }}
                />
              </label>
              <label className="text-xs">
                {t("videoCaptions.color")}
                <input
                  className={`${field} h-9`}
                  type="color"
                  value={value.style.color}
                  disabled={busy}
                  onChange={(event) => {
                    const color = event.target.value;
                    if (/^#[0-9a-fA-F]{6}$/.test(color))
                      onChange({ ...value, style: { ...value.style, color } });
                  }}
                />
              </label>
              <label className="text-xs">
                {t("videoCaptions.position")}
                <Select
                  className="mt-1"
                  value={value.style.position}
                  disabled={busy}
                  onValueChange={(position) =>
                    onChange({ ...value, style: { ...value.style, position } })
                  }
                  options={(["top", "middle", "bottom"] as const).map(
                    (position) => ({
                      value: position,
                      label: t(`videoCaptions.${position}`),
                    }),
                  )}
                />
              </label>
            </div>
          ) : (
            <p className="text-[11px] text-muted-foreground">
              {t("videoCaptions.softHelp")}
            </p>
          )}
          <p className="text-[11px] text-muted-foreground">
            {t("videoCaptions.previewHelp")}
          </p>
          <p className="text-[11px] text-muted-foreground">
            {t("videoCaptions.snapshotHelp")}
          </p>
        </>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </section>
  );
}
