/** Settings for model-routed Ollama, MLX and Diffusers image generation. */

import { useState } from "react";
import { installModuleModels } from "@/api/client";
import { Cpu, Workflow } from "lucide-react";

import { useToolsStore } from "@/store/toolsStore";
import { useT } from "@/store/settingsStore";
import { cn } from "@/lib/utils";
import type { ToolInfo } from "@/api/toolsClient";
import { SectionHeader } from "@/components/ui/primitives";
import { SettingToggle } from "@/components/brain/ToolsTab";

// ─── Shared input styling ──────────────────────────────────────────

const inputClass =
  "h-9 rounded-lg border border-border/60 bg-transparent px-3 text-[13px] text-foreground placeholder:text-muted-foreground/70 outline-none transition-colors focus:border-primary/50 focus:ring-2 focus:ring-primary/20 disabled:opacity-50";

// ─── Provider card shell ───────────────────────────────────────────

function ProviderCard({
  icon,
  title,
  subtitle,
  enabled,
  onToggle,
  canToggle,
  badge,
  children,
}: {
  icon: React.ReactNode;
  title: string;
  subtitle: string;
  enabled: boolean;
  onToggle: (v: boolean) => void;
  canToggle: boolean;
  /** Optional element shown instead of the toggle (e.g. "Coming soon"). */
  badge?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div
      className={cn(
        "rounded-xl border border-border/60 bg-card p-4 transition-opacity",
        !enabled && "opacity-70",
      )}
    >
      <div className="flex items-center gap-3">
        <span
          className={cn(
            "flex h-8 w-8 shrink-0 items-center justify-center rounded-lg",
            enabled
              ? "bg-primary/10 text-primary"
              : "bg-secondary text-muted-foreground/80",
          )}
        >
          {icon}
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[13.5px] font-medium text-foreground">
            {title}
          </div>
          <div className="truncate text-xs text-muted-foreground/80">
            {subtitle}
          </div>
        </div>
        {badge ??
          (canToggle && (
            <SettingToggle
              checked={enabled}
              label={title}
              onChange={onToggle}
            />
          ))}
      </div>
      {enabled && children && (
        <div className="mt-3 divide-y divide-border/50 border-t border-border/50 pt-1">
          {children}
        </div>
      )}
    </div>
  );
}

// ─── One label + control row inside a provider card ────────────────

function CardField({
  label,
  help,
  children,
}: {
  label: string;
  help?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-center gap-4 py-2.5">
      <div className="min-w-0 flex-1">
        <div className="text-[13px] text-foreground">{label}</div>
        {help && (
          <div className="mt-0.5 text-xs leading-relaxed text-muted-foreground/70">
            {help}
          </div>
        )}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

// ─── Numeric field ─────────────────────────────────────────────────

function NumberField({
  label,
  value,
  onCommit,
  min = 1,
  max = 60,
}: {
  label: string;
  value: number;
  onCommit: (v: number) => void;
  min?: number;
  max?: number;
}) {
  const [local, setLocal] = useState(String(value));
  return (
    <CardField label={label}>
      <input
        type="number"
        min={min}
        max={max}
        value={local}
        onChange={(e) => setLocal(e.target.value)}
        onBlur={() => {
          const n = Math.max(min, Math.min(max, parseInt(local, 10) || min));
          setLocal(String(n));
          if (n !== value) onCommit(n);
        }}
        className={`${inputClass} w-20 text-right`}
      />
    </CardField>
  );
}

// ─── Main component ────────────────────────────────────────────────

type ProviderCfg = Record<string, unknown>;

export function ImageGenCustom({ tool }: { tool: ToolInfo }) {
  const t = useT();
  const updateConfig = useToolsStore((s) => s.updateConfig);
  const [installing, setInstalling] = useState(false);
  const [installStatus, setInstallStatus] = useState("");
  const install = async () => {
    setInstalling(true);
    setInstallStatus("Preparing image generation…");
    let failed = false;
    try {
      const ok = await installModuleModels("image_generation", (event) => {
        if (event.event === "pull_error") {
          failed = true;
          setInstallStatus(String(event.error));
        } else if (event.event === "pull_status") {
          setInstallStatus(String(event.status));
        }
      });
      if (ok && !failed) setInstallStatus("Image model is ready.");
      else if (!failed)
        setInstallStatus("Installation could not finish. Please retry.");
    } finally {
      setInstalling(false);
    }
  };

  const providers = (tool.config.custom?.providers ?? {}) as Record<
    string,
    ProviderCfg
  >;

  const patchProvider = (name: string, patch: ProviderCfg) => {
    updateConfig(tool.tool, {
      custom: {
        providers: {
          ...providers,
          [name]: { ...providers[name], ...patch },
        },
      },
    });
  };

  const useMLX =
    tool.profile_models?.some((model) => model.precision === "Q8") ?? false;
  const backendNames: Array<"mflux" | "diffusers" | "ollama"> = useMLX
    ? ["mflux", "diffusers", "ollama"]
    : ["diffusers", "ollama"];
  const enabled = (p: ProviderCfg) => p?.enabled !== false;

  return (
    <section>
      <SectionHeader title={t("brain.tools.imagegen.providers")} />
      <div className="space-y-3">
        {backendNames.map((providerName) => {
          const config = (providers[providerName] ??
            (providerName === "mflux"
              ? providers.diffusers
              : {})) as ProviderCfg;
          return (
            <ProviderCard
              key={providerName}
              icon={<Cpu className="h-4 w-4" />}
              title={
                {
                  mflux: "MLX · Apple Silicon",
                  diffusers: "Diffusers",
                  ollama: "Ollama",
                }[providerName]
              }
              subtitle={
                providerName === "mflux"
                  ? "Generate and edit using managed Apple Silicon models."
                  : providerName === "ollama"
                    ? "Use installed Ollama image models when its runtime supports image generation."
                    : "Use the selected managed Diffusers model on a compatible local runtime."
              }
              enabled={enabled(config)}
              canToggle={true}
              onToggle={(v) => patchProvider(providerName, { enabled: v })}
            >
              <CardField
                label="Free chat model memory"
                help="Unload the chat model before generating an image. It reloads when the conversation continues."
              >
                <SettingToggle
                  checked={config?.release_chat_model !== false}
                  label="Free chat model memory"
                  onChange={(value) =>
                    patchProvider(providerName, { release_chat_model: value })
                  }
                />
              </CardField>
              <NumberField
                label={t("brain.tools.imagegen.timeout")}
                value={Number(config?.timeout_s ?? 600)}
                min={1}
                max={7200}
                onCommit={(v) => patchProvider(providerName, { timeout_s: v })}
              />
            </ProviderCard>
          );
        })}

        <div className="space-y-2">
          <button
            type="button"
            disabled={installing}
            onClick={() => void install()}
            className="rounded-md border border-border px-3 py-2 text-xs hover:bg-accent disabled:opacity-50"
          >
            {installing
              ? "Installing…"
              : "Install / repair managed image models"}
          </button>
          {installStatus && (
            <p
              role="status"
              className="break-words text-xs text-muted-foreground"
            >
              {installStatus}
            </p>
          )}
        </div>

        {useMLX && (
          <p className="text-xs leading-relaxed text-muted-foreground">
            MLX generation defaults to SPAN enhancement. For an alternative
            finish, open an image’s menu and choose “Enhance with RealESRGAN”.
            Controls follow the model selected in Studio; Ollama models are
            managed in Brain → Models.
          </p>
        )}
        {/* ComfyUI — planned provider, not yet configurable */}
        <ProviderCard
          icon={<Workflow className="h-4 w-4" />}
          title="ComfyUI"
          subtitle={t("brain.tools.imagegen.comfyuiSubtitle")}
          enabled={false}
          canToggle={false}
          onToggle={() => {}}
          badge={
            <span className="shrink-0 rounded-md bg-warning/10 px-1.5 py-0.5 text-[10.5px] font-medium text-warning">
              {t("brain.tools.imagegen.comingSoon")}
            </span>
          }
        />
      </div>
    </section>
  );
}
