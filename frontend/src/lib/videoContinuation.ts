import { validVideoDuration } from "./videoDuration.ts";
import type { VideoAsset } from "../api/videoClient.ts";
export function canExtendVideo(asset: VideoAsset, seconds: number = 1) {
  return (
    validVideoDuration(seconds) &&
    Number.isFinite(asset.duration) &&
    Math.round(asset.duration * 24) >= 17 &&
    Math.round(asset.duration * 24) + seconds * 24 <= 720
  );
}
