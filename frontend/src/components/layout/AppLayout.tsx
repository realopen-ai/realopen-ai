import { ErrorBoundary } from "@/components/ui/ErrorBoundary";
import { loadAutomationNotifications } from "@/lib/automationNotifications";
import { sideTabRouteKey } from "@/lib/rightPanelTabs";
import { useState, useEffect, useRef, lazy, Suspense } from "react";
import {
  Panel,
  Group,
  Separator,
  useDefaultLayout,
  type PanelImperativeHandle,
} from "react-resizable-panels";
import { Sidebar, MobileMenuButton } from "@/components/layout/Sidebar";
import { RightPanel, RightPanelToggle } from "@/components/layout/RightPanel";
import { ChatArea } from "@/components/chat/ChatArea";
import { MobileTabBar } from "@/components/layout/MobileTabBar";
import { FileExplorer } from "@/components/file-explorer/FileExplorer";
import { connectModelManagerEvents } from "@/store/modelManagerStore";
import { lazyPage } from "@/components/ui/LazyPage";
import { useUIStore } from "@/store/uiStore";
import { useSandboxStore } from "@/store/sandboxStore";
import { useChatStore } from "@/store/chatStore";
import { useT } from "@/store/settingsStore";
import { useLocation, useParams } from "react-router-dom";
import { useNotebookStore } from "@/store/notebookStore";
import {
  isBrainRoute,
  isWorkspaceRoute,
  isProjectsRoute,
  isAutomationsRoute,
  isLearnRoute,
  isStudioRoute,
} from "@/lib/appRoutes";
import { rightPanelVisibilityAfterResize } from "@/lib/panelLayout";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { LensImagePreview } from "@/components/workspace/LensImagePreview";
import { LensImageResults } from "@/components/workspace/LensImageResults";
import { ImageViewer } from "@/components/chat/ImageViewer";
import { CitationPreviewDialog } from "@/components/learn/CitationPreview";

const AutomationsPage = lazyPage(() =>
  import("@/components/automations/AutomationsPage").then(
    (m) => m.AutomationsPage,
  ),
);
const ProjectsPage = lazyPage(() =>
  import("@/components/projects/ProjectsPage").then((m) => m.ProjectsPage),
);
const BrainPage = lazyPage(() =>
  import("@/components/brain/BrainPage").then((m) => m.BrainPage),
);
const WorkspacePage = lazyPage(() =>
  import("@/components/workspace/WorkspacePage").then((m) => m.WorkspacePage),
);
const StudioPage = lazyPage(() =>
  import("@/components/studio/StudioPage").then((m) => m.StudioPage),
);
const LearnPage = lazyPage(() =>
  import("@/components/learn/LearnPage").then((m) => m.LearnPage),
);
const NotebookWorkspace = lazyPage(() =>
  import("@/components/learn/NotebookWorkspace").then(
    (m) => m.NotebookWorkspace,
  ),
);

const TerminalPane = lazy(() =>
  import("@/components/terminal/TerminalPane").then((m) => ({
    default: m.TerminalPane,
  })),
);

function TerminalLoader() {
  const t = useT();
  return (
    <div className="flex items-center justify-center h-full bg-terminal-bg">
      <div className="flex items-center gap-2 text-muted-foreground">
        <div className="w-4 h-4 border-2 border-primary border-t-transparent rounded-full animate-spin" />
        <span className="text-[12px]">{t("panel.loadingTerminal")}</span>
      </div>
    </div>
  );
}

export function AppLayout() {
  useEffect(connectModelManagerEvents, []);
  const chatListFailed = useChatStore((s) => s.conversationsError !== null);
  useEffect(() => {
    if (!chatListFailed) return;
    const timer = setInterval(() => {
      const { isLoadingConversations, loadConversations } =
        useChatStore.getState();
      // A newer load would replace one that is only slow.
      if (!isLoadingConversations) void loadConversations();
    }, 5000);
    return () => clearInterval(timer);
  }, [chatListFailed]);
  useEffect(() => {
    const controller = new AbortController();
    const events = new EventSource("/api/automations/events");
    events.onmessage = () => {
      void useChatStore.getState().loadConversations();
      void loadAutomationNotifications(controller.signal);
      window.dispatchEvent(new Event("realopen-automation-chats"));
    };
    return () => {
      controller.abort();
      events.close();
    };
  }, []);
  const rightPanelOpen = useUIStore((s) => s.rightPanelOpen);
  const setRightPanelOpen = useUIStore((s) => s.setRightPanelOpen);
  const mobileTab = useUIStore((s) => s.mobileTab);
  const location = useLocation();
  const { pathname } = location;
  const routeKey = sideTabRouteKey(location);
  const { notebookId } = useParams();
  const showNotebook = !!notebookId && pathname.startsWith("/learn/notebooks/");
  const sideTabs = useUIStore((s) => s.sideTabs);
  const activeSideTab = useUIStore((s) => s.activeSideTab);
  const clearSideTabs = useUIStore((s) => s.clearSideTabs);
  const closeSideTab = useUIStore((s) => s.closeSideTab);
  const mobileActivity = sideTabs.find(
    (tab) => tab.routeKey === routeKey && tab.key === activeSideTab,
  );
  useEffect(() => clearSideTabs(routeKey), [clearSideTabs, routeKey]);
  const notebook = useNotebookStore((s) => s.notebook);
  const notebookConversationId =
    notebook && notebook.id === notebookId
      ? notebook.conversation_id
      : undefined;
  const notebookMobileTab = useNotebookStore((s) => s.mobileTab);
  const [notebookWide, setNotebookWide] = useState(
    () => window.matchMedia("(min-width: 1280px)").matches,
  );
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1280px)");
    const listener = () => setNotebookWide(query.matches);
    query.addEventListener("change", listener);
    return () => query.removeEventListener("change", listener);
  }, []);
  const showBrainPage = isBrainRoute(pathname);
  const showWorkspacePage = isWorkspaceRoute(pathname);
  const showStudioPage = isStudioRoute(pathname);
  const showProjectsPage = isProjectsRoute(pathname);
  const showAutomationsPage = isAutomationsRoute(pathname);
  const showLearnPage = isLearnRoute(pathname);
  const fullWidthPage =
    showNotebook || showStudioPage || showProjectsPage || showAutomationsPage;
  const previousRightPanel = useRef<boolean | null>(null);
  useEffect(() => {
    if (fullWidthPage) {
      if (previousRightPanel.current === null)
        previousRightPanel.current = useUIStore.getState().rightPanelOpen;
      setRightPanelOpen(false);
    } else if (previousRightPanel.current !== null) {
      setRightPanelOpen(previousRightPanel.current);
      previousRightPanel.current = null;
    }
  }, [fullWidthPage, setRightPanelOpen]);
  const hideChatPage =
    showBrainPage ||
    showWorkspacePage ||
    showStudioPage ||
    showProjectsPage ||
    showAutomationsPage ||
    (showLearnPage && !showNotebook);
  const [desktop, setDesktop] = useState(
    () => window.matchMedia("(min-width: 768px)").matches,
  );
  useEffect(() => {
    const query = window.matchMedia("(min-width: 768px)");
    const listener = () => setDesktop(query.matches);
    query.addEventListener("change", listener);
    return () => query.removeEventListener("change", listener);
  }, []);
  const fetchFileTree = useSandboxStore((s) => s.fetchFileTree);
  const t = useT();

  const rightPanelRef = useRef<PanelImperativeHandle>(null);
  const mainLayout = useDefaultLayout({
    id: "main-layout",
    panelIds: ["main-content", "main-workspace"],
  });

  // Track whether the user is actively dragging the resize handle.
  // When NOT dragging, apply CSS transition for smooth expand/collapse.
  // When dragging, no transition so resize feels instant.
  const [isResizing, setIsResizing] = useState(true);

  useEffect(() => {
    const finishResize = () => setIsResizing(false);
    window.addEventListener("pointerup", finishResize);
    window.addEventListener("pointercancel", finishResize);
    return () => {
      window.removeEventListener("pointerup", finishResize);
      window.removeEventListener("pointercancel", finishResize);
    };
  }, []);

  useEffect(() => {
    setIsResizing(true);
    const timeout = setTimeout(() => setIsResizing(false), 100);
    return () => clearTimeout(timeout);
  }, []);

  useEffect(() => {
    fetchFileTree();
    // Load models from backend
    useChatStore.getState().loadModels();
    // Load module info from backend
    useChatStore.getState().loadModules();
    // Load conversations from backend
    useChatStore.getState().loadConversations();
  }, [fetchFileTree]);

  // Sync right panel open/close with imperative handle
  const panelOpen = rightPanelOpen;
  useEffect(() => {
    const panel = rightPanelRef.current;
    if (!panel) return;

    // Notebooks have their own Studio column, and the image Studio needs the
    // full width for its compact two-column view. Saved pane sizes and
    // mount-time onExpand callbacks must not reopen the ordinary workspace.
    if (fullWidthPage) {
      if (!panel.isCollapsed()) panel.collapse();
      return;
    }

    const { rightPanelWidth, setRightPanelWidth } = useUIStore.getState();
    if (panelOpen && panel.isCollapsed()) {
      panel.resize(`${rightPanelWidth ?? 40}%`);
    } else if (!panelOpen && !panel.isCollapsed()) {
      if (rightPanelWidth === null)
        setRightPanelWidth(panel.getSize().asPercentage);
      panel.collapse();
    }
  }, [panelOpen, fullWidthPage]);

  return (
    <div className="flex h-full w-full overflow-hidden bg-background">
      <Sidebar />

      <div className="relative flex-1 flex flex-col min-w-0">
        {/* Keep model installs and readiness consistent when resizing Brain. */}
        {showBrainPage && (
          <div className="absolute inset-0 z-30 overflow-y-auto bg-background">
            <ErrorBoundary resetKey={pathname}>
              <BrainPage />
            </ErrorBoundary>
          </div>
        )}
        {/* A single Studio stays mounted across responsive layout changes. */}
        {showStudioPage && (
          <div className="absolute inset-0 z-30 bg-background">
            <ErrorBoundary resetKey={pathname}>
              <StudioPage />
            </ErrorBoundary>
          </div>
        )}
        {showProjectsPage && (
          <div className="absolute inset-0 z-30 overflow-y-auto bg-background [scrollbar-gutter:stable]">
            <ErrorBoundary resetKey={pathname}>
              <ProjectsPage />
            </ErrorBoundary>
          </div>
        )}
        {showAutomationsPage && (
          <div className="absolute inset-0 z-30 overflow-y-auto bg-background [scrollbar-gutter:stable]">
            <ErrorBoundary resetKey={pathname}>
              <AutomationsPage />
            </ErrorBoundary>
          </div>
        )}
        {/* Desktop: resizable panes */}
        <div className="hidden md:flex flex-1 min-h-0">
          <Group
            orientation="horizontal"
            data-animate-panels={!isResizing}
            {...mainLayout}
            onLayoutChanged={(layout, meta) => {
              mainLayout.onLayoutChanged(layout, meta);
              if (meta.isUserInteraction && !showNotebook) {
                useUIStore
                  .getState()
                  .setRightPanelWidth(layout["main-workspace"]);
              }
            }}
          >
            <Panel id="main-content" defaultSize="60%" minSize="35%">
              <div className="relative h-full overflow-hidden">
                {/* Keep ChatArea mounted while browsing application routes.
                    It owns live text streams and the voice WebSocket, so
                    replacing it here would terminate in-flight work. */}
                <div
                  className={
                    showNotebook
                      ? `h-full pt-24 xl:pt-14 xl:ms-64 xl:me-72 ${!notebookWide && notebookMobileTab !== "chat" ? "invisible" : ""}`
                      : `h-full ${hideChatPage ? "invisible" : ""}`
                  }
                  inert={
                    hideChatPage ||
                    (showNotebook &&
                      !notebookWide &&
                      notebookMobileTab !== "chat")
                  }
                  aria-hidden={
                    hideChatPage ||
                    (showNotebook &&
                      !notebookWide &&
                      notebookMobileTab !== "chat") ||
                    undefined
                  }
                >
                  <ErrorBoundary resetKey={pathname}>
                    <ChatArea
                      notebookMode={showNotebook}
                      notebookConversationId={notebookConversationId}
                      drawMessages={desktop}
                    />
                  </ErrorBoundary>
                </div>
                {showNotebook && desktop && (
                  <ErrorBoundary resetKey={pathname}>
                    <NotebookWorkspace id={notebookId!} />
                  </ErrorBoundary>
                )}
                {showLearnPage && !showNotebook && desktop && (
                  <div className="absolute inset-0 z-30 overflow-y-auto bg-background">
                    <ErrorBoundary resetKey={pathname}>
                      <LearnPage />
                    </ErrorBoundary>
                  </div>
                )}
                {showWorkspacePage && desktop && (
                  <div className="absolute inset-0 z-30 overflow-y-auto bg-background">
                    <ErrorBoundary resetKey={pathname}>
                      <WorkspacePage />
                    </ErrorBoundary>
                  </div>
                )}
              </div>
            </Panel>

            <Separator
              className={
                fullWidthPage
                  ? "hidden"
                  : "w-px bg-border/50 transition-colors hover:bg-primary/50 active:bg-primary/70"
              }
              onPointerDownCapture={() => setIsResizing(true)}
            />

            <Panel
              id="main-workspace"
              panelRef={rightPanelRef}
              defaultSize="40%"
              minSize="25%"
              maxSize="55%"
              collapsible
              collapsedSize={0}
              onResize={(size, _id, previousSize) => {
                const open = rightPanelVisibilityAfterResize(
                  size.asPercentage,
                  previousSize?.asPercentage,
                  fullWidthPage,
                );
                if (open !== null) setRightPanelOpen(open);
              }}
            >
              <div
                className={fullWidthPage ? "hidden" : "h-full overflow-hidden"}
                inert={fullWidthPage}
              >
                <ErrorBoundary resetKey={pathname}>
                  <RightPanel
                    routeKey={routeKey}
                    visible={desktop && rightPanelOpen && !fullWidthPage}
                  />
                </ErrorBoundary>
              </div>
            </Panel>
          </Group>

          {!panelOpen && !fullWidthPage && !showBrainPage && (
            <div
              className={
                hideChatPage
                  ? // Floats, so these pages keep the same width as the others.
                    "absolute end-3 top-2 z-30"
                  : "flex shrink-0 items-start justify-center pt-2 pe-1 ps-0.5"
              }
            >
              <RightPanelToggle />
            </div>
          )}
        </div>

        {/* Mobile: tabbed views */}
        <div className="relative flex md:hidden flex-1 flex-col min-h-0 overflow-hidden">
          {/* `hidden` preserves the mounted chat runtime when the user opens
              a mobile utility tab. Routed pages are layered above it so an
              active voice call remains controllable. */}
          <div
            className={
              showNotebook
                ? `h-full pt-24 ${notebookMobileTab !== "chat" ? "invisible" : ""}`
                : mobileTab === "chat" && !hideChatPage
                  ? "h-full"
                  : "hidden"
            }
            inert={
              hideChatPage || (showNotebook && notebookMobileTab !== "chat")
            }
            aria-hidden={
              hideChatPage ||
              (showNotebook && notebookMobileTab !== "chat") ||
              undefined
            }
          >
            <ErrorBoundary resetKey={pathname}>
              <ChatArea
                notebookMode={showNotebook}
                notebookConversationId={notebookConversationId}
                drawMessages={!desktop}
              />
            </ErrorBoundary>
          </div>

          {!showLearnPage &&
            !showWorkspacePage &&
            !showStudioPage &&
            !showProjectsPage &&
            !showAutomationsPage &&
            !showBrainPage &&
            mobileTab === "files" && (
              <div className="flex-1 flex flex-col bg-card">
                <div className="flex h-11 items-center border-b border-border/60 px-2">
                  <MobileMenuButton />
                  <h2 className="ms-1 text-[13.5px] font-medium text-foreground">
                    {t("panel.fileExplorer")}
                  </h2>
                </div>
                <div className="flex-1 overflow-hidden">
                  <ErrorBoundary resetKey={pathname}>
                    <FileExplorer />
                  </ErrorBoundary>
                </div>
              </div>
            )}
          {!showLearnPage &&
            !showWorkspacePage &&
            !showStudioPage &&
            !showProjectsPage &&
            !showAutomationsPage &&
            !showBrainPage &&
            mobileTab === "terminal" && (
              <div className="flex-1 flex flex-col bg-card">
                <div className="flex h-11 items-center border-b border-border/60 px-2">
                  <MobileMenuButton />
                  <h2 className="ms-1 text-[13.5px] font-medium text-foreground">
                    {t("panel.terminal")}
                  </h2>
                </div>
                <div className="flex-1 overflow-hidden">
                  <ErrorBoundary resetKey={pathname}>
                    <Suspense fallback={<TerminalLoader />}>
                      <TerminalPane />
                    </Suspense>
                  </ErrorBoundary>
                </div>
              </div>
            )}

          {showWorkspacePage && !desktop && (
            <div className="absolute inset-0 z-30 overflow-y-auto bg-background">
              <ErrorBoundary resetKey={pathname}>
                <WorkspacePage />
              </ErrorBoundary>
            </div>
          )}
          {showNotebook && !desktop && (
            <ErrorBoundary resetKey={pathname}>
              <NotebookWorkspace id={notebookId!} />
            </ErrorBoundary>
          )}
          {showLearnPage && !showNotebook && !desktop && (
            <div className="absolute inset-0 z-30 overflow-y-auto bg-background">
              <ErrorBoundary resetKey={pathname}>
                <LearnPage />
              </ErrorBoundary>
            </div>
          )}
          {!showLearnPage &&
            !showWorkspacePage &&
            !showStudioPage &&
            !showProjectsPage &&
            !showAutomationsPage &&
            !showBrainPage && <MobileTabBar />}
        </div>
        <ImageViewer />
        {!desktop &&
          (mobileActivity?.activity.kind === "lens-image" ||
            mobileActivity?.activity.kind === "lens-results") && (
            <Dialog
              open
              onOpenChange={(open) => !open && closeSideTab(mobileActivity.key)}
            >
              <DialogContent className="max-h-[90dvh] overflow-y-auto p-0">
                <DialogTitle className="sr-only">
                  {mobileActivity.activity.title}
                </DialogTitle>
                <DialogDescription className="sr-only">
                  {t("lens.preview")}
                </DialogDescription>
                {mobileActivity.activity.kind === "lens-results" ? (
                  <LensImageResults images={mobileActivity.activity.images} />
                ) : (
                  <LensImagePreview id={mobileActivity.activity.id} />
                )}
              </DialogContent>
            </Dialog>
          )}
        {!desktop &&
          !showNotebook &&
          mobileActivity?.activity.kind === "citation" && (
            <CitationPreviewDialog
              key={mobileActivity.key}
              source={mobileActivity.activity.source}
              onClose={() => closeSideTab(mobileActivity.key)}
            />
          )}
      </div>
    </div>
  );
}
