import { validVideoDuration } from "./videoDuration.ts";
import type { VideoAsset } from "../api/videoClient.ts";
export function canExtendVideo(asset: VideoAsset, seconds: number = 1) {
  return (
    validVideoDuration(seconds) &&
    asset.origin === "generated" &&
    asset.recipe.model === "ltx:Lightricks/LTX-Video-2B-0.9.8" &&
    asset.recipe.output === "720p" &&
    asset.width === 1152 &&
    asset.height === 720 &&
    !asset.audio &&
    Number.isFinite(asset.duration) &&
    asset.duration >= 17 / 24 &&
    Math.round(asset.duration * 24) + seconds * 24 <= 720
  );
}
