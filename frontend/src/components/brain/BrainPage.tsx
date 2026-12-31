import { MobileMenuButton } from "@/components/layout/Sidebar";
import { useLocation, useNavigate } from "react-router-dom";
import { useT } from "@/store/settingsStore";
import {
  PageContainer,
  PageHeader,
  PageTabs,
} from "@/components/ui/primitives";
import { MemoriesTab } from "@/components/brain/MemoriesTab";
import { SkillsTab } from "@/components/brain/SkillsTab";
import { HistoryTab } from "@/components/brain/HistoryTab";
import { ModelsTab } from "@/components/brain/ModelsTab";
import { ToolsTab } from "@/components/brain/ToolsTab";
import { ConnectionsTab } from "@/components/brain/ConnectionsTab";
import { brainTabPath, getBrainRoute, type BrainTab } from "@/lib/appRoutes";

export function BrainPage() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { tab, itemId } = getBrainRoute(pathname);
  const t = useT();

  const tabs: { key: BrainTab; label: string }[] = [
    { key: "memories", label: t("brain.memories") },
    { key: "history", label: t("brain.history") },
    { key: "skills", label: t("brain.skills") },
    { key: "tools", label: t("brain.tools") },
    { key: "connections", label: t("connections.title") },
    { key: "models", label: t("models.title") },
  ];

  return (
    <div className="h-full w-full overflow-y-auto bg-background [scrollbar-gutter:stable]">
      <PageContainer width="list" className="pb-16">
        <PageHeader
          leading={<MobileMenuButton />}
          title={t("brain.title")}
          description={t("brain.description")}
        />

        <PageTabs
          label={t("brain.title")}
          tabs={tabs}
          active={tab}
          onSelect={(key) => navigate(brainTabPath(key))}
        />

        {/* Consistent content container across all tabs */}
        <div className="pt-6">
          {tab === "memories" && <MemoriesTab />}
          {tab === "history" && (
            <HistoryTab onOpenConversation={(id) => navigate(`/${id}`)} />
          )}
          {tab === "skills" && <SkillsTab />}
          {tab === "models" && <ModelsTab />}
          {tab === "connections" && (
            <ConnectionsTab
              selected={itemId}
              onSelect={(id) =>
                navigate(id ? `/brain/connections/${id}` : "/brain/connections")
              }
            />
          )}
          {tab === "tools" && (
            <ToolsTab
              selectedTool={itemId}
              onSelectTool={(id) =>
                navigate(
                  id
                    ? `/brain/tools/${encodeURIComponent(id)}`
                    : "/brain/tools",
                )
              }
            />
          )}
        </div>
      </PageContainer>
    </div>
  );
}
