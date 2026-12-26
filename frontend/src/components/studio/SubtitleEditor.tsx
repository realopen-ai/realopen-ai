import { newId } from "@/lib/insecurePage";
import { cn } from "@/lib/utils";
import { fieldClass } from "@/components/ui/field";
import { transcriptDraft, unsavedTranscripts } from "@/lib/unsavedWork";
import { errorText } from "@/lib/errorText";
import { textDirection } from "@/lib/textDirection";
import { useEffect, useState } from "react";
import { Play, Plus, Trash2, Download, Save } from "lucide-react";
import {
  transcriptionClient,
  type Transcript,
} from "@/api/transcriptionClient";
import {
  activeSubtitle,
  subtitleError,
  type SubtitleCue,
} from "@/lib/subtitleCues";
import { AudioPlayer } from "@/components/ui/AudioPlayer";
import { VideoPlayer } from "@/components/ui/VideoPlayer";
import { Button } from "@/components/ui/button";
import { useT } from "@/store/settingsStore";

export function SubtitleEditor({
  transcript,
  active,
  onDirty,
  onSaved,
}: {
  transcript: Transcript;
  active: boolean;
  onDirty: (value: boolean) => void;
  onSaved: (value: Transcript) => void;
}) {
  const t = useT();
  const [cues, setCues] = useState<SubtitleCue[]>(() => {
    const original = transcript.cues ?? [];
    const draft = transcriptDraft(transcript.id, JSON.stringify(original));
    return draft?.cues ?? original;
  });
  const [saved, setSaved] = useState(() =>
    JSON.stringify(transcript.cues ?? []),
  );
  const [time, setTime] = useState(0);
  const [position, setPosition] = useState<{ time: number }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dirty = JSON.stringify(cues) !== saved;
  const invalid = subtitleError(cues, transcript.duration);
  const current = activeSubtitle(cues, time);
  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
  useEffect(() => {
    if (dirty) unsavedTranscripts.set(transcript.id, { base: saved, cues });
    else unsavedTranscripts.delete(transcript.id);
  }, [transcript.id, dirty, saved, cues]);
  useEffect(() => () => onDirty(false), [onDirty]);
  const seek = (seconds: number) => {
    if (Number.isFinite(seconds)) {
      setPosition({
        time: Math.max(0, Math.min(transcript.duration, seconds)),
      });
      setTime(seconds);
    }
  };
  const update = (index: number, patch: Partial<SubtitleCue>) =>
    setCues((old) =>
      old.map((cue, i) => (i === index ? { ...cue, ...patch } : cue)),
    );
  async function save() {
    if (invalid || busy) return;
    setBusy(true);
    setError("");
    try {
      const value = await transcriptionClient.saveCues(transcript.id, cues);
      setCues(value.cues ?? []);
      setSaved(JSON.stringify(value.cues ?? []));
      onSaved(value);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="space-y-3" aria-label={t("subtitles.editor")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-medium">
          {t("subtitles.editor")}{" "}
          <span className="text-muted-foreground">({cues.length})</span>
        </h4>
        <span className="rounded-md bg-secondary px-2 py-1 text-[11px]">
          {t(
            transcript.subtitle_timing === "edited"
              ? "subtitles.manual"
              : transcript.subtitle_timing === "aligned"
                ? "subtitles.wordAligned"
                : transcript.subtitle_timing === "mixed"
                  ? "subtitles.mixed"
                  : "subtitles.estimated",
          )}
        </span>
      </div>
      <p className="text-xs text-muted-foreground">
        {t(
          transcript.subtitle_timing === "aligned"
            ? "subtitles.alignedHelp"
            : transcript.subtitle_timing === "estimated"
              ? "subtitles.timingHelp"
              : "subtitles.reviewHelp",
        )}
      </p>
      {transcript.alignment_warning && (
        <p role="status" className="text-xs text-muted-foreground">
          {t("subtitles.alignmentWarning")}
        </p>
      )}
      {transcript.preview_url && (
        <div className="space-y-2 rounded-lg border border-border bg-background p-3">
          {transcript.preview?.kind === "video" ? (
            <div className="relative">
              <VideoPlayer
                src={transcript.preview_url}
                label={transcript.name}
                previewPosition={position}
                onTimeChange={setTime}
                shortcutsEnabled={active}
              />
              {current && (
                <div
                  className="pointer-events-none absolute inset-x-4 bottom-26 flex justify-center"
                  aria-label={t("subtitles.captionPreview")}
                >
                  <span className="whitespace-pre-line rounded bg-black/80 px-3 py-1 text-center text-sm text-white">
                    {current.text}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <>
              <AudioPlayer
                src={transcript.preview_url}
                label={transcript.name}
                duration={transcript.duration}
                previewPosition={position}
                onTimeChange={setTime}
                analyzeWaveform={false}
                shortcutsEnabled={active}
              />
              <p
                className="min-h-10 whitespace-pre-line text-center text-sm"
                aria-label={t("subtitles.captionPreview")}
              >
                {current?.text ?? ""}
              </p>
            </>
          )}
        </div>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      {invalid && (
        <p role="alert" className="text-xs text-danger">
          {t(`subtitles.error.${invalid}`)}
        </p>
      )}
      <div
        className="max-h-[55vh] space-y-2 overflow-y-auto"
        aria-label={t("subtitles.cues")}
      >
        {cues.map((cue, index) => (
          <div
            key={cue.id}
            className={`space-y-2 rounded-lg border p-3 ${current?.id === cue.id ? "border-primary bg-primary/5" : "border-border"}`}
            aria-current={current?.id === cue.id ? "true" : undefined}
          >
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Button
                size="xs"
                variant="ghost"
                disabled={busy}
                aria-label={`${t("subtitles.seek")} ${index + 1}`}
                onClick={() => seek(cue.start)}
              >
                <Play className="h-3 w-3" />
                {index + 1}
              </Button>
              {(["start", "end"] as const).map((field) => (
                <label key={field} className="flex items-center gap-1">
                  <span>{t(`subtitles.${field}`)}</span>
                  <input
                    type="number"
                    min={0}
                    max={transcript.duration}
                    step={0.05}
                    value={Number.isFinite(cue[field]) ? cue[field] : ""}
                    disabled={busy}
                    aria-label={`${t(`subtitles.${field}`)} ${index + 1}`}
                    className={cn(fieldClass, "h-8 w-23 px-2 tabular-nums")}
                    onChange={(event) => {
                      const value = event.target.valueAsNumber;
                      update(index, { [field]: value });
                      seek(value);
                    }}
                  />
                </label>
              ))}
              <Button
                size="xs"
                variant="ghost"
                className="ms-auto"
                disabled={busy}
                aria-label={`${t("subtitles.remove")} ${index + 1}`}
                onClick={() =>
                  setCues((old) => old.filter((_, i) => i !== index))
                }
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
            <textarea
              dir={textDirection(cue.text)}
              aria-label={`${t("subtitles.text")} ${index + 1}`}
              rows={2}
              maxLength={1000000}
              value={cue.text}
              disabled={busy}
              className="w-full resize-y rounded border border-border bg-background p-2 text-sm"
              onChange={(event) => update(index, { text: event.target.value })}
            />
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="outline"
          disabled={busy || cues.length >= 3000}
          onClick={() => {
            const start =
              Math.round(
                Math.min(time, Math.max(0, transcript.duration - 0.1)) * 1000,
              ) / 1000;
            setCues((old) =>
              [
                ...old,
                {
                  id: newId(),
                  start,
                  end: Math.min(transcript.duration, start + 2),
                  text: "",
                },
              ].sort((a, b) => a.start - b.start),
            );
          }}
        >
          <Plus />
          {t("subtitles.add")}
        </Button>
        <Button
          size="sm"
          disabled={!dirty || !!invalid || busy}
          onClick={() => void save()}
        >
          <Save />
          {t("transcribe.save")}
        </Button>
        {(["srt", "vtt"] as const).map((format) => (
          <Button
            key={format}
            size="sm"
            variant="outline"
            disabled={dirty || busy || !cues.length || !!invalid}
            asChild
          >
            <a
              href={
                !dirty && !invalid && cues.length
                  ? transcriptionClient.exportUrl(transcript.id, format)
                  : undefined
              }
              download
              onClick={(event) => {
                if (dirty || busy || invalid || !cues.length)
                  event.preventDefault();
              }}
            >
              <Download />
              {format.toUpperCase()}
            </a>
          </Button>
        ))}
      </div>
      {dirty && (
        <p role="status" className="text-xs text-muted-foreground">
          {t("transcribe.saveBeforeExport")}
        </p>
      )}
    </section>
  );
}
