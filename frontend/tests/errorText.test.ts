import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";
import { NOT_SHOWN } from "./helpers/serverMessagesNotShown.ts";
import "./helpers/viteCompat.ts";

// The settings store needs a localStorage before it is loaded.
(globalThis as { window?: unknown }).window = {
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const { errorText } = await import("../src/lib/errorText.ts");
const { useSettingsStore } = await import("../src/store/settingsStore.ts");
const { loadLanguage } = await import("../src/i18n/index.ts");
await Promise.all([loadLanguage("fr"), loadLanguage("ar")]);

const read = (path: string) =>
  readFileSync(new URL(path, import.meta.url), "utf8");
const locale = (language: string) =>
  JSON.parse(read(`../src/i18n/locales/${language}.json`));

const speak = (language: "en" | "fr" | "ar") =>
  useSettingsStore.setState({ language });

test("a server that does not answer is explained in every language", () => {
  for (const language of ["en", "fr", "ar"] as const) {
    speak(language);
    for (const message of [
      "Failed to fetch",
      "Load failed",
      "NetworkError when attempting to fetch resource.",
      "Bad Gateway",
      "HTTP 503",
    ])
      assert.equal(
        errorText(new TypeError(message), "Other"),
        locale(language)["errors.offline"],
      );
  }
});

test("an upload that the web server refuses for its size says so", () => {
  speak("fr");
  for (const message of ["HTTP 413", "Request Entity Too Large"])
    assert.equal(
      errorText(new Error(message), "Upload failed"),
      locale("fr")["errors.contentTooLarge"],
    );
});

test("bare statuses never reach the screen", () => {
  speak("fr");
  const fr = locale("fr");
  assert.equal(errorText(new Error("Not Found")), fr["errors.notFound"]);
  assert.equal(errorText(new Error("HTTP 404"), "Échec"), "Échec");
  for (const message of [
    "",
    "HTTP 500",
    "Internal Server Error",
    "Request failed (422)",
    "Agent settings request failed: 500",
    "Invalid saved image response.",
    "Unexpected end of JSON input",
  ])
    assert.equal(errorText(new Error(message)), fr["errors.unexpected"]);
  assert.equal(errorText(undefined, "Échec"), "Échec");
});

test("known server messages are translated and others are kept", () => {
  speak("ar");
  assert.equal(
    errorText(new Error("Workspace quota exceeded")),
    locale("ar")["errors.workspaceFull"],
  );
  assert.equal(errorText(new Error("Disk 3 is full")), "Disk 3 is full");
  assert.equal(errorText("constructor"), "constructor");
  speak("en");
});

test("server messages with details are translated too", () => {
  speak("fr");
  const fr = locale("fr");
  for (const [message, key] of [
    ["The download server returned HTTP 503. Please retry.", "modelDownload"],
    [
      "Installation could not finish (OSError). Retry the download.",
      "modelDownload",
    ],
    ["Unsupported file type: .xyz. Allowed: pdf, txt", "fileType"],
    ["Digestion failed: boom", "documentFailed"],
    ["No preview available for .zip files", "previewFailed"],
    [
      "Document preview unavailable — LibreOffice is not installed.",
      "libreOfficeMissing",
    ],
    ["PDF preview unavailable — no PDF renderer", "previewFailed"],
    ["Audio export could not finish. Refresh", "ffmpegMissing"],
    ["Skill 'notes' already exists", "skillExists"],
    ["Image generation timed out. Retry with a smaller model.", "imageTimeout"],
    ["Install or repair the selected image model first.", "imageModelMissing"],
    ["The image runtime is outdated. Restart RealOpen-AI.", "imageRestart"],
    ["The selected area was unchanged. Try again.", "imageUnchanged"],
    [
      "This resolution exceeds the selected profile's memory.",
      "imageResolution",
    ],
    ["Cannot reach Ollama. Start its runtime and retry.", "ollamaOffline"],
    ["Ollama returned an invalid image event.", "imageFailed"],
    [
      "Ollama 0.33.1 is not supported for image generation. Ollama removed it.",
      "ollamaImages",
    ],
    ["Long videos require the LTX-Video 2B MLX runtime.", "videoLongModel"],
    ["Enable Video Generation before extending a clip.", "videoOff"],
    ["Choose a non-empty file under 100 MiB.", "fileTooLarge"],
    [
      "Host runtime unavailable or outdated. Start/restart it.",
      "searchService",
    ],
    ["brew is not installed or not on PATH. Install it.", "installerMissing"],
    [
      "brew install failed (exit code 1). If administrator access is required, run it.",
      "installAdmin",
    ],
    ["brew removal failed (exit code 1). Run it.", "removeAdmin"],
    [
      "brew finished, but Tesseract is not detectable. Check.",
      "installNotFound",
    ],
    [
      "Tesseract was not installed by this native runtime. Manage it.",
      "removeElsewhere",
    ],
    ["Cannot connect to the AI engine. Is it running?", "engineOffline"],
    [
      "AI engine error: Client error '404 Not Found' for url 'http://localhost:11434/api/chat'\nFor more information check: https://example.com/404",
      "engineModelMissing",
    ],
    [
      "AI engine error: Client error '429 Too Many Requests' for url 'https://api.groq.com'",
      "engineLimit",
    ],
    ["AI engine error: Client error '401 Unauthorized' for url", "engineKey"],
    ["AI engine error: ", "responseFailed"],
    [
      "Cannot prepare a safe context budget: Narrow the request.",
      "engineContext",
    ],
    ["/note is unavailable. Check Brain → Tools.", "commandOff"],
    [
      "Preview unavailable — LibreOffice is not installed.",
      "libreOfficeMissing",
    ],
    ["Choose a mask under 20 MiB.", "imageTooLarge"],
  ])
    assert.equal(errorText(new Error(message)), fr[`errors.${key}`], message);
  assert.equal(
    errorText(
      new Error("AI engine error: model requires more system memory (9 GiB)"),
    ),
    fr["job.lowMemory"],
  );
  speak("en");
});

test("every translated server message still exists on the server", () => {
  const table = read("../src/lib/errorText.ts").split("const OFFLINE")[0];
  const messages = [...table.matchAll(/"([^"]+)":\s*"errors\.\w+"/g)].map(
    (match) => match[1],
  );
  assert.ok(messages.length > 40);
  const folder = new URL("../../backend/app/", import.meta.url);
  const server = readdirSync(folder, { recursive: true })
    .map(String)
    .filter((name) => name.endsWith(".py"))
    .map((name) => readFileSync(new URL(name, folder), "utf8"))
    .join("\n");
  assert.deepEqual(
    messages.filter((message) => !server.includes(message)),
    [],
  );
});

test("new server messages are translated or known not to be shown", () => {
  const text = String.raw`((?:\s*f?"(?:[^"\\]|\\.)*")+)`;
  const anywhere = [
    // 499: the browser has already left.
    String.raw`HTTPException\(\s*(?:status_code=)?(?!499)\d{3},\s*(?:detail=)?\(?${text}`,
    String.raw`_sse_event\(\s*"error",\s*\{\s*"error":${text}`,
  ];
  // The reasons why a command such as /find cannot run.
  const commands = String.raw`\n {8,16}error = \(?${text}(?:\s*if [^\n]+\s*else${text})?`;
  const folder = new URL("../../backend/app/", import.meta.url);
  const found = new Set<string>();
  for (const name of readdirSync(folder, { recursive: true }).map(String)) {
    if (!name.endsWith(".py")) continue;
    const source = readFileSync(new URL(name, folder), "utf8");
    const patterns = /agent.service\.py$/.test(name)
      ? [...anywhere, commands]
      : anywhere;
    for (const pattern of patterns)
      for (const match of source.matchAll(new RegExp(pattern, "g")))
        for (const literal of match.slice(1).filter(Boolean))
          found.add(
            [...literal.matchAll(/"((?:[^"\\]|\\.)*)"/g)]
              .map((part) => part[1])
              .join("")
              .replace(/\{[^}]*\}/g, "{}"),
          );
  }
  assert.ok(found.size > 250);
  speak("fr");
  const english = [...found].filter((message) => {
    const example = message.replaceAll("{}", "7");
    return errorText(example) === example;
  });
  speak("en");
  // Translate these in lib/errorText.ts, or add them to NOT_SHOWN.
  assert.deepEqual(
    english.filter((message) => !NOT_SHOWN.includes(message)),
    [],
  );
  assert.deepEqual(
    NOT_SHOWN.filter((message) => !english.includes(message)),
    [],
  );
});

test("screens do not show raw error messages", () => {
  const folder = new URL("../src/components/", import.meta.url);
  const raw = readdirSync(folder, { recursive: true })
    .map(String)
    .filter((name) => name.endsWith(".tsx"))
    .filter((name) =>
      /set\w*Error\((?:\(\w+ as Error\)|\w+)\.message\)|set\w*Error\(String\(|\{(?:job|group|state)\.error\}|\{(?:error \|\| )?\w+Queue\.error\(\)\}|instanceof Error && \w+\.message\)|\{\w+\??\.indexing_error\}/.test(
        readFileSync(new URL(name, folder), "utf8"),
      ),
    );
  assert.deepEqual(raw, []);
});
