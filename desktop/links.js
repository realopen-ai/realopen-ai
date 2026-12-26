"use strict";

/** What to do with an address the page wants to open: "app", "browser" or "block". */
function destination(target, app) {
  let url;
  try {
    url = new URL(target);
  } catch {
    return "block";
  }
  if (url.protocol === "blob:") return url.origin === app ? "app" : "block";
  if (app && url.origin === app) return "app";
  // Never file: or an app's own scheme; an answer may contain any link.
  return ["http:", "https:", "mailto:"].includes(url.protocol)
    ? "browser"
    : "block";
}

const ALLOWED = new Set([
  "media",
  "notifications",
  "clipboard-sanitized-write",
  "clipboard-read",
  "fullscreen",
]);

/** Only the app's own page may use the microphone, and nothing may use the camera. */
function permitted(permission, origin, app, mediaTypes = []) {
  return (
    Boolean(app) &&
    origin === app &&
    ALLOWED.has(permission) &&
    !mediaTypes.includes("video")
  );
}

module.exports = { destination, permitted };
