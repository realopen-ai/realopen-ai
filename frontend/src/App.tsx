import { useEffect, useState } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ThemeManager } from "@/components/settings/ThemeManager";
import { AppLayout } from "@/components/layout/AppLayout";
import { fetchSetupStatus } from "@/api/setupClient";
import { ResponseCompletionToasts } from "@/components/ui/ResponseCompletionToasts";
import { LoadError } from "@/components/ui/LoadError";
import { useLeaveGuard } from "@/lib/leaveGuard";
import { ignoreStrayFiles } from "@/lib/useFileDrop";
import { lazyPage } from "@/components/ui/LazyPage";
import { useT } from "@/store/settingsStore";

const SetupWizard = lazyPage(() =>
  import("@/components/setup/SetupWizard").then((m) => m.SetupWizard),
);

export default function App() {
  const t = useT();
  useLeaveGuard();
  useEffect(ignoreStrayFiles, []);
  const [setupNeeded, setSetupNeeded] = useState<boolean | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    // The server may still be starting: ask again until it answers. No answer
    // says nothing about whether setup was done.
    let timer: ReturnType<typeof setTimeout> | undefined;
    let current = true;
    fetchSetupStatus()
      .then((status) => {
        if (current) setSetupNeeded(!status.setup_complete);
      })
      .catch((reason: Error) => {
        if (!current) return;
        setError(reason.message);
        timer = setTimeout(() => setAttempt((count) => count + 1), 3000);
      });
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [attempt]);

  // Still checking
  if (setupNeeded === null) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background p-4">
        <ThemeManager />
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
          <p className="text-[14px] text-muted-foreground">
            {t("learn.loading")}
          </p>
          {error && (
            <LoadError
              error={error}
              onRetry={() => setAttempt((count) => count + 1)}
            />
          )}
        </div>
      </div>
    );
  }

  // Show setup wizard if setup hasn't been completed
  if (setupNeeded) {
    return (
      <TooltipProvider>
        <ThemeManager />
        <SetupWizard />
      </TooltipProvider>
    );
  }

  // Normal app
  return (
    <TooltipProvider>
      <ThemeManager />
      <ResponseCompletionToasts />
      <Routes>
        <Route path="/" element={<AppLayout />} />
        <Route path="/learn" element={<AppLayout />} />
        <Route path="/learn/quizzes" element={<AppLayout />} />
        <Route path="/learn/quizzes/:quizId" element={<AppLayout />} />
        <Route path="/learn/quizzes/:quizId/take" element={<AppLayout />} />
        <Route path="/learn/notebooks" element={<AppLayout />} />
        <Route path="/learn/notebooks/:notebookId" element={<AppLayout />} />
        <Route path="/learn/notes" element={<AppLayout />} />
        <Route path="/learn/notes/:noteId" element={<AppLayout />} />
        <Route path="/learn/flashcards" element={<AppLayout />} />
        <Route path="/learn/review" element={<AppLayout />} />
        <Route path="/learn/flashcards/:deckId" element={<AppLayout />} />
        <Route path="/learn/flashcards/:deckId/study" element={<AppLayout />} />
        <Route path="/brain" element={<AppLayout />} />
        <Route path="/brain/memories" element={<AppLayout />} />
        <Route path="/brain/history" element={<AppLayout />} />
        <Route path="/brain/skills" element={<AppLayout />} />
        <Route path="/brain/tools" element={<AppLayout />} />
        <Route path="/brain/models" element={<AppLayout />} />
        <Route path="/brain/tools/:toolId" element={<AppLayout />} />
        <Route path="/brain/connections" element={<AppLayout />} />
        <Route path="/brain/connections/:id" element={<AppLayout />} />
        <Route path="/studio" element={<AppLayout />} />
        <Route path="/projects/:projectId?" element={<AppLayout />} />
        <Route path="/automations" element={<AppLayout />} />
        <Route path="/workspace" element={<AppLayout />} />
        <Route path="/workspace/documents" element={<AppLayout />} />
        <Route path="/workspace/images" element={<AppLayout />} />
        <Route path="/workspace/artifacts" element={<AppLayout />} />
        <Route
          path="/workspace/artifacts/:artifactId"
          element={<AppLayout />}
        />
        <Route path="/workspace/templates" element={<AppLayout />} />
        <Route path="/workspace/generated" element={<AppLayout />} />
        <Route path="/workspace/assets" element={<AppLayout />} />
        <Route path="/workspace/sandboxes" element={<AppLayout />} />
        <Route path="/:conversationId" element={<AppLayout />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </TooltipProvider>
  );
}
