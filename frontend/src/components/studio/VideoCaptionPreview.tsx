import { useEffect, useState, type CSSProperties, type RefObject } from "react";
import { activeSubtitle } from "@/lib/subtitleCues";
import { defaultCaptionStyle, type VideoCaptions } from "@/lib/videoCaptions";
import { useT } from "@/store/settingsStore";

export function VideoCaptionPreview({
  container,
  value,
  time,
  width,
  height,
}: {
  container: RefObject<HTMLDivElement | null>;
  value: VideoCaptions | null;
  time: number;
  width: number;
  height: number;
}) {
  const t = useT();
  const [box, setBox] = useState({
    left: 0,
    top: 0,
    width: 0,
    height: 0,
    controlsTop: 0,
  });
  useEffect(() => {
    const parent = container.current;
    const video = parent?.querySelector("video");
    if (!parent || !video) return;
    const measure = () => {
      const rect = video.getBoundingClientRect();
      const bounds = parent.getBoundingClientRect();
      const ratio = (video.videoWidth || width) / (video.videoHeight || height);
      const frameWidth = Math.min(rect.width, rect.height * ratio);
      const frameHeight = frameWidth / ratio;
      setBox({
        left: rect.left - bounds.left + (rect.width - frameWidth) / 2,
        top: rect.top - bounds.top + (rect.height - frameHeight) / 2,
        width: frameWidth,
        height: frameHeight,
        controlsTop:
          (parent
            .querySelector(".studio-video-controls")
            ?.getBoundingClientRect().top ?? rect.bottom) - bounds.top,
      });
    };
    const observer = new ResizeObserver(measure);
    observer.observe(video);
    const controls = parent.querySelector(".studio-video-controls");
    if (controls) observer.observe(controls);
    video.addEventListener("loadedmetadata", measure);
    measure();
    return () => {
      observer.disconnect();
      video.removeEventListener("loadedmetadata", measure);
    };
  }, [container, width, height]);
  const cue = activeSubtitle(value?.cues ?? [], time);
  if (!cue || !box.height) return null;
  const style = value?.mode === "burn" ? value.style : defaultCaptionStyle;
  const fontSize = (style.size * box.height) / 720;
  const controlsClearance = Math.max(
    0,
    Math.min(
      box.top + box.height * 0.95 - box.controlsTop + 8,
      box.height * 0.95 - fontSize * 1.25 * 3,
    ),
  );
  const offset =
    style.position === "top"
      ? box.height * 0.05
      : style.position === "middle"
        ? box.height / 2
        : box.height * 0.95;
  return (
    <div
      aria-label={t("videoCaptions.preview")}
      data-position={style.position}
      className="studio-video-caption pointer-events-none absolute whitespace-pre-line text-center"
      style={
        {
          left: box.left + box.width * 0.05,
          top:
            style.position === "bottom"
              ? `calc(${box.top + offset}px - var(--studio-caption-offset, 0px))`
              : box.top + offset,
          "--studio-caption-clearance": `${controlsClearance}px`,
          width: box.width * 0.9,
          transform:
            style.position === "top"
              ? undefined
              : style.position === "middle"
                ? "translateY(-50%)"
                : "translateY(-100%)",
          fontFamily: {
            sans: "Arial, sans-serif",
            serif: '"Times New Roman", serif',
            mono: '"Courier New", monospace',
          }[style.font],
          fontSize,
          lineHeight: 1.25,
          color: style.color,
          textShadow:
            "-1px -1px 1px black, 1px -1px 1px black, -1px 1px 1px black, 1px 1px 1px black",
        } as CSSProperties
      }
    >
      {cue.text}
    </div>
  );
}
