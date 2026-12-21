import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const appLayout = readFileSync(
  new URL("../src/components/layout/AppLayout.tsx", import.meta.url),
  "utf8",
);
const voiceSession = readFileSync(
  new URL("../src/voice/useVoiceSession.ts", import.meta.url),
  "utf8",
);
const chatArea = readFileSync(
  new URL("../src/components/chat/ChatArea.tsx", import.meta.url),
  "utf8",
);

test("routed application pages keep the chat runtime mounted", () => {
  const desktopRuntime = appLayout.indexOf("<ChatArea");
  const workspaceOverlay = appLayout.indexOf("showWorkspacePage &&");
  const brainOverlay = appLayout.indexOf("showBrainPage &&");

  assert.ok(desktopRuntime >= 0);
  assert.ok(workspaceOverlay > desktopRuntime);
  assert.ok(brainOverlay >= 0);
  assert.equal((appLayout.match(/<BrainPage/g) ?? []).length, 1);
  assert.match(appLayout, /notebookConversationId=\{notebookConversationId\}/);
  assert.doesNotMatch(
    appLayout,
    /showWorkspacePage\s*\?\s*\(\s*<WorkspacePage/,
  );
});

test("voice sessions are ended explicitly, not by conversation navigation", () => {
  assert.doesNotMatch(
    voiceSession,
    /conversation changed — stopping voice session/,
  );
  assert.doesNotMatch(
    voiceSession,
    /client\.activeConversationId\s*!==\s*options\.conversationId/,
  );
  assert.match(voiceSession, /clientRef\.current\?\.stop\(\)/);
  assert.match(voiceSession, /clientRef\.current\?\.destroy\(\)/);
});

test("new text and voice conversations become addressable before streaming", () => {
  const creation = chatArea.indexOf(
    "convId = await store.createConversation(temporary)",
  );
  const route = chatArea.indexOf(
    "navigate(`/${convId}`, { replace: true })",
    creation,
  );
  const stream = chatArea.indexOf("await streamChat(", creation);

  assert.ok(creation >= 0);
  assert.ok(route > creation);
  assert.ok(stream > route);
  assert.match(
    chatArea,
    /onConversationCreated: \(convId\) => \{\s*setTemporaryMode\(false\);\s*setPendingConvId\(convId\);\s*navigate\(`\/\$\{convId\}`/,
  );
});

test("full-width pages collapse ordinary workspace panes and notebooks use tabs below wide desktop widths", () => {
  assert.match(
    appLayout,
    /if \(fullWidthPage\) \{\s*if \(!panel.isCollapsed\(\)\) panel.collapse\(\);\s*return;/,
  );
  assert.match(appLayout, /\[panelOpen, fullWidthPage\]/);
  assert.match(
    appLayout,
    /fullWidthPage =\s*showNotebook \|\| showStudioPage \|\| showProjectsPage \|\| showAutomationsPage/,
  );
  assert.match(appLayout, /min-width: 1280px/);
  assert.match(appLayout, /xl:ms-64 xl:me-72/);
});

test("notebook chat deck artifacts open the notebook study experience", () => {
  const artifact = readFileSync(
    new URL("../src/components/learn/DeckArtifact.tsx", import.meta.url),
    "utf8",
  );
  const workspace = readFileSync(
    new URL("../src/components/learn/NotebookWorkspace.tsx", import.meta.url),
    "utf8",
  );
  assert.match(artifact, /new CustomEvent\("notebook-study"/);
  assert.match(
    workspace,
    /window.addEventListener\("notebook-study", listener\)/,
  );
  assert.match(workspace, /detail\?\.notebookId === id/);
  assert.match(workspace, /<StudySession deckId=\{study\}/);
});
