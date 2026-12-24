import { LoadError } from "@/components/ui/LoadError";
import { errorText } from "@/lib/errorText";
import { useEffect, useCallback, useState } from "react";
import {
  Monitor,
  Cpu,
  HardDrive,
  Cpu as GpuIcon,
  Check,
  ChevronRight,
  ChevronLeft,
  ChevronDown,
  Loader2,
  AlertTriangle,
  Download,
  Bot,
  Image,
  Puzzle,
  Zap,
  ArrowRight,
  Volume2,
  AudioLines,
  Package,
  RefreshCw,
} from "lucide-react";
import {
  useSetupStore,
  type SetupStep,
  type PullRow,
} from "@/store/setupStore";
import type { SetupModule } from "@/api/setupClient";
import {
  serverText,
  t,
  useSettingsStore,
  useT,
  type Language,
} from "@/store/settingsStore";
import { cn } from "@/lib/utils";
import { modelBytes } from "@/lib/modelManager";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogTrigger,
} from "@/components/ui/dialog";

// ─── Step indicator ──────────────────────────────────────────────

const STEPS: { key: SetupStep; num: number }[] = [
  { key: "welcome", num: 1 },
  { key: "prerequisites", num: 2 },
  { key: "hardware", num: 3 },
  { key: "modules", num: 4 },
  { key: "review", num: 5 },
  { key: "installing", num: 6 },
  { key: "done", num: 7 },
];

function StepIndicator({ current }: { current: SetupStep }) {
  const currentIdx = STEPS.findIndex((s) => s.key === current);
  return (
    <div
      role="img"
      aria-label={t("setup.step", {
        current: currentIdx + 1,
        count: STEPS.length,
      })}
      className="flex items-center gap-1 px-2"
    >
      {STEPS.map((step, idx) => (
        <div key={step.key} className="flex items-center gap-1">
          <div
            className={cn(
              "w-7 h-7 rounded-full flex items-center justify-center text-[11px] font-medium transition-all",
              idx < currentIdx
                ? "bg-emerald-500 text-white"
                : idx === currentIdx
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary text-muted-foreground",
            )}
          >
            {idx < currentIdx ? <Check className="w-3.5 h-3.5" /> : step.num}
          </div>
          {idx < STEPS.length - 1 && (
            <div
              className={cn(
                "w-4 h-0.5 rounded-full transition-colors",
                idx < currentIdx ? "bg-emerald-500" : "bg-secondary",
              )}
            />
          )}
        </div>
      ))}
    </div>
  );
}

// Each in its own language, so that everyone finds theirs.
const LANGUAGE_NAMES: Record<Language, string> = {
  en: "English",
  fr: "Français",
  ar: "العربية",
};

/** The language is the first thing to choose: settings come after setup. */
function LanguagePicker() {
  const language = useSettingsStore((s) => s.language);
  const setLanguage = useSettingsStore((s) => s.setLanguage);
  return (
    <div
      role="radiogroup"
      aria-label={t("setup.language")}
      className="mb-6 flex gap-1 rounded-lg bg-secondary p-1"
    >
      {(Object.keys(LANGUAGE_NAMES) as Language[]).map((code) => (
        <button
          key={code}
          type="button"
          role="radio"
          aria-checked={language === code}
          lang={code}
          onClick={() => setLanguage(code)}
          className={cn(
            "rounded-md px-3 py-1.5 text-[13px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
            language === code
              ? "bg-card font-medium text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {LANGUAGE_NAMES[code]}
        </button>
      ))}
    </div>
  );
}

// ─── Module Icon ──────────────────────────────────────────────────

function ModuleIcon({ icon, className }: { icon: string; className?: string }) {
  switch (icon) {
    case "bot":
      return <Bot className={className} />;
    case "image":
      return <Image className={className} />;
    default:
      return <Puzzle className={className} />;
  }
}

// ─── Welcome Step ─────────────────────────────────────────────────

function WelcomeStep() {
  const setStep = useSetupStore((s) => s.setStep);
  return (
    <div className="flex flex-col items-center justify-center py-8 text-center">
      <LanguagePicker />
      <div className="w-16 h-16 rounded-2xl bg-primary/10 flex items-center justify-center mb-6">
        <Zap className="w-8 h-8 text-primary" />
      </div>
      <h2 className="text-2xl font-bold text-foreground mb-3">
        {t("setup.welcome.title")}
      </h2>
      <p className="text-muted-foreground text-[14px] max-w-md leading-relaxed mb-2">
        {t("setup.welcome.subtitle")}
      </p>
      <p className="text-muted-foreground/80 text-[12px] max-w-sm leading-relaxed mb-8">
        {t("setup.welcome.offline")}
      </p>
      <button
        onClick={() => setStep("prerequisites")}
        className="flex items-center gap-2 px-6 py-3 rounded-xl bg-primary text-primary-foreground font-medium text-[14px] hover:bg-primary/90 transition-colors"
      >
        {t("setup.welcome.getStarted")}
        <ArrowRight className="w-4 h-4 rtl:rotate-180" />
      </button>
    </div>
  );
}

// ─── Prerequisites Step ───────────────────────────────────────────

function PrerequisitesStep() {
  const setStep = useSetupStore((s) => s.setStep);
  const checking = useSetupStore((s) => s.isLoadingHardware);
  const checkError = useSetupStore((s) => s.loadError);
  const checkAgain = useSetupStore((s) => s.loadHardwareInfo);
  const hardwareInfo = useSetupStore((s) => s.hardwareInfo);

  const checks = [
    {
      label: "Docker",
      ok: hardwareInfo?.docker_available ?? false,
      detail: hardwareInfo?.docker_available
        ? t("setup.prerequisites.dockerOk")
        : t("setup.prerequisites.dockerMissing"),
    },
    {
      label: "Ollama",
      ok: hardwareInfo?.ollama_installed ?? false,
      detail: hardwareInfo?.ollama_installed
        ? t("setup.prerequisites.ollamaOk")
        : t("setup.prerequisites.ollamaMissing"),
    },
    {
      label: t("setup.prerequisites.ollamaServer"),
      ok: hardwareInfo?.ollama_running ?? false,
      detail: hardwareInfo?.ollama_running
        ? t("setup.prerequisites.serverOk")
        : t("setup.prerequisites.serverMissing"),
    },
  ];

  return (
    <div className="py-4">
      <h3 className="text-[16px] font-semibold text-foreground mb-1">
        {t("setup.prerequisites.title")}
      </h3>
      <p className="text-[13px] text-muted-foreground mb-5">
        {t("setup.prerequisites.subtitle")}
      </p>
      <div className="space-y-3">
        {checks.map((check) => (
          <div
            key={check.label}
            className={cn(
              "flex items-start gap-3 p-3 rounded-xl border",
              check.ok
                ? "border-emerald-500/20 bg-emerald-500/5"
                : "border-amber-500/20 bg-amber-500/5",
            )}
          >
            <div
              className={cn(
                "w-6 h-6 rounded-full flex items-center justify-center shrink-0 mt-0.5",
                check.ok
                  ? "bg-emerald-500 text-white"
                  : "bg-amber-500 text-white",
              )}
            >
              {check.ok ? (
                <Check className="w-3.5 h-3.5" />
              ) : (
                <AlertTriangle className="w-3.5 h-3.5" />
              )}
            </div>
            <div>
              <p className="text-[13px] font-medium text-foreground">
                {check.label}
              </p>
              <p className="text-[12px] text-muted-foreground">
                {check.detail}
              </p>
            </div>
          </div>
        ))}
      </div>
      {checkError && (
        <p role="alert" className="mt-3 text-[12px] text-danger">
          {errorText(checkError)}
        </p>
      )}
      {checks.some((check) => !check.ok) && (
        <button
          onClick={() => void checkAgain()}
          disabled={checking}
          className="mt-3 flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[12.5px] text-foreground transition-colors hover:bg-accent disabled:opacity-60"
        >
          <RefreshCw
            className={cn("h-3.5 w-3.5", checking && "animate-spin")}
          />
          {t("setup.prerequisites.checkAgain")}
        </button>
      )}
      <div className="flex items-center justify-between mt-6">
        <button
          onClick={() => setStep("welcome")}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-[13px] text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
        >
          <ChevronLeft className="w-4 h-4 rtl:rotate-180" />
          {t("setup.back")}
        </button>
        <button
          onClick={() => setStep("hardware")}
          className="flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground font-medium text-[13px] hover:bg-primary/90 transition-colors"
        >
          {t("setup.continue")}
          <ChevronRight className="w-4 h-4 rtl:rotate-180" />
        </button>
      </div>
    </div>
  );
}

// ─── Hardware Step ────────────────────────────────────────────────

function HardwareStep() {
  const setStep = useSetupStore((s) => s.setStep);
  const hardwareInfo = useSetupStore((s) => s.hardwareInfo);
  const profiles = useSetupStore((s) => s.profiles);
  const selectedProfile = useSetupStore((s) => s.selectedProfile);
  const setSelectedProfile = useSetupStore((s) => s.setSelectedProfile);
  const [showAllProfiles, setShowAllProfiles] = useState(false);

  if (!hardwareInfo) return null;

  const gigabytes = (count: number) => t("setup.hardware.gigabytes", { count });
  const gpuTypeDisplay =
    hardwareInfo.gpu_type === "nvidia"
      ? "NVIDIA (CUDA)"
      : hardwareInfo.gpu_type === "apple"
        ? "Apple Silicon"
        : t("setup.hardware.noGpu");

  const vramDisplay =
    hardwareInfo.gpu_type === "nvidia"
      ? gigabytes(hardwareInfo.gpu_vram_gb)
      : hardwareInfo.gpu_type === "apple"
        ? t("setup.hardware.unified", { size: gigabytes(hardwareInfo.ram_gb) })
        : t("setup.hardware.notApplicable");

  const recommendedProfile = hardwareInfo.recommended_profile;

  // Split profiles: recommended first, then others
  const recommendedEntry = [
    recommendedProfile,
    profiles[recommendedProfile],
  ] as const;
  const otherEntries = Object.entries(profiles).filter(
    ([name]) => name !== recommendedProfile,
  );

  return (
    <div className="py-4">
      <h3 className="text-[16px] font-semibold text-foreground mb-1">
        {t("setup.hardware.title")}
      </h3>
      <p className="text-[13px] text-muted-foreground mb-5">
        {t("setup.hardware.subtitle")}
      </p>

      {/* Hardware info card */}
      <div className="rounded-xl border border-border bg-card p-4 mb-5">
        <div className="grid grid-cols-2 gap-3">
          <InfoRow
            icon={<Monitor className="w-4 h-4" />}
            label={t("setup.hardware.platform")}
            value={hardwareInfo.platform_display}
          />
          <InfoRow
            icon={<Cpu className="w-4 h-4" />}
            label={t("setup.hardware.cpu")}
            value={hardwareInfo.cpu_name}
          />
          <InfoRow
            icon={<HardDrive className="w-4 h-4" />}
            label={t("setup.hardware.ram")}
            value={gigabytes(hardwareInfo.ram_gb)}
          />
          <InfoRow
            icon={<GpuIcon className="w-4 h-4" />}
            label={t("setup.hardware.gpu")}
            value={gpuTypeDisplay}
          />
          <InfoRow
            icon={<HardDrive className="w-4 h-4" />}
            label={t("setup.hardware.vram")}
            value={vramDisplay}
          />
          <InfoRow
            icon={<Cpu className="w-4 h-4" />}
            label={t("setup.hardware.cores")}
            value={`${hardwareInfo.cpu_cores}`}
          />
        </div>
      </div>

      {/* Profile selection */}
      <h4 className="text-[14px] font-medium text-foreground mb-3">
        {t("setup.hardware.recommendedProfile")}
      </h4>
      <div className="space-y-2">
        {/* Recommended profile — always shown with green border */}
        {recommendedEntry[1] && (
          <ProfileCard
            name={recommendedEntry[0]}
            profile={recommendedEntry[1]}
            isSelected={selectedProfile === recommendedEntry[0]}
            isRecommended={true}
            onSelect={() => setSelectedProfile(recommendedEntry[0])}
          />
        )}

        {/* Expandable "More profiles" toggle */}
        {otherEntries.length > 0 && (
          <>
            <button
              onClick={() => setShowAllProfiles(!showAllProfiles)}
              className="flex items-center gap-1.5 w-full py-2 px-1 text-[12px] text-muted-foreground hover:text-foreground transition-colors"
            >
              <ChevronDown
                className={cn(
                  "w-3.5 h-3.5 transition-transform",
                  showAllProfiles && "rotate-180",
                )}
              />
              <span>
                {showAllProfiles
                  ? t("setup.hardware.hideProfiles")
                  : t("setup.hardware.showProfiles", {
                      count: otherEntries.length,
                    })}
              </span>
            </button>

            {/* Other profiles — only shown when expanded */}
            {showAllProfiles && (
              <div className="space-y-2 max-h-64 overflow-y-auto pe-1">
                {otherEntries.map(([name, profile]) => (
                  <ProfileCard
                    key={name}
                    name={name}
                    profile={profile}
                    isSelected={selectedProfile === name}
                    isRecommended={false}
                    onSelect={() => setSelectedProfile(name)}
                  />
                ))}
              </div>
            )}
          </>
        )}
      </div>

      <div className="flex items-center justify-between mt-6">
        <button
          onClick={() => setStep("prerequisites")}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-[13px] text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
        >
          <ChevronLeft className="w-4 h-4 rtl:rotate-180" />
          {t("setup.back")}
        </button>
        <button
          onClick={() => setStep("modules")}
          className="flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground font-medium text-[13px] hover:bg-primary/90 transition-colors"
        >
          {t("setup.continue")}
          <ChevronRight className="w-4 h-4 rtl:rotate-180" />
        </button>
      </div>
    </div>
  );
}

function ProfileCard({
  name,
  profile,
  isSelected,
  isRecommended,
  onSelect,
}: {
  name: string;
  profile: {
    label: string;
    description: string;
    models: { id: string; description: string; size: string }[];
  };
  isSelected: boolean;
  isRecommended: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      onClick={onSelect}
      className={cn(
        "w-full text-start p-3 rounded-xl border transition-all",
        isRecommended && isSelected
          ? "border-emerald-500/40 bg-emerald-500/5 ring-1 ring-emerald-500/20"
          : isSelected
            ? "border-primary/30 bg-primary/5 ring-1 ring-primary/20"
            : "border-border bg-card hover:bg-accent",
      )}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div
            className={cn(
              "w-4 h-4 rounded-full border-2 flex items-center justify-center",
              isSelected
                ? isRecommended
                  ? "border-emerald-500"
                  : "border-primary"
                : "border-muted-foreground/30",
            )}
          >
            {isSelected && (
              <div
                className={cn(
                  "w-1.5 h-1.5 rounded-full",
                  isRecommended ? "bg-emerald-500" : "bg-primary",
                )}
              />
            )}
          </div>
          <span className="text-[13px] font-medium text-foreground">
            {serverText(`profiles.${name}.label`, profile.label)}
          </span>
        </div>
        {isRecommended && (
          <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-500 font-medium">
            {t("setup.hardware.recommended")}
          </span>
        )}
      </div>
      <p className="text-[12px] text-muted-foreground mt-1 ms-6">
        {serverText(`profiles.${name}.description`, profile.description)}
      </p>
      <div className="flex flex-wrap gap-1 mt-2 ms-6">
        {profile.models.slice(0, 3).map((m) => (
          <span
            key={m.id}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-secondary text-[11px] text-muted-foreground"
          >
            {m.description || m.id}
          </span>
        ))}
        {profile.models.length > 3 && (
          <span className="text-[11px] text-muted-foreground/70">
            {t("setup.hardware.moreModels", {
              count: profile.models.length - 3,
            })}
          </span>
        )}
      </div>
    </button>
  );
}

function InfoRow({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
}) {
  return (
    <div className="flex items-start gap-2">
      <span className="text-muted-foreground mt-0.5 shrink-0">{icon}</span>
      <div>
        <p className="text-[11px] text-muted-foreground/80 uppercase tracking-wider">
          {label}
        </p>
        <p className="text-[13px] text-foreground font-medium truncate">
          {value}
        </p>
      </div>
    </div>
  );
}

// ─── Modules Step ─────────────────────────────────────────────────

function ModulesStep() {
  const setStep = useSetupStore((s) => s.setStep);
  const modules = useSetupStore((s) => s.modules);
  const enabledModules = useSetupStore((s) => s.enabledModules);
  const selectedProfile = useSetupStore((s) => s.selectedProfile);
  const toggleModule = useSetupStore((s) => s.toggleModule);
  const searchProviders = useSetupStore((s) => s.searchProviders);
  const searchProvidersLoaded = useSetupStore((s) => s.searchProvidersLoaded);
  const loadSearchProviders = useSetupStore((s) => s.loadSearchProviders);
  const toggleSearchProvider = useSetupStore((s) => s.toggleSearchProvider);
  const searchError = useSetupStore((s) => s.error);

  useEffect(() => {
    void loadSearchProviders();
  }, [loadSearchProviders]);

  return (
    <div className="py-4">
      <h3 className="text-[16px] font-semibold text-foreground mb-1">
        {t("setup.modules.title")}
      </h3>
      <p className="text-[13px] text-muted-foreground mb-5">
        {t("setup.modules.subtitle")}
      </p>
      <div className="space-y-3">
        {modules.map((mod) => {
          const isEnabled = enabledModules.includes(mod.name);
          const isAvailable = mod.availability[selectedProfile] ?? false;
          const canToggle = !mod.required && isAvailable;

          return (
            <ModuleSetupCard
              key={mod.name}
              module={mod}
              enabled={isEnabled}
              available={isAvailable}
              canToggle={canToggle}
              onToggle={() => toggleModule(mod.name)}
              selectedProfile={selectedProfile}
            />
          );
        })}
      </div>

      <div className="mt-6 space-y-3">
        <h3 className="text-[16px] font-semibold">{t("setup.search.title")}</h3>
        <p className="text-[13px] text-muted-foreground">
          {t("setup.search.description")}
        </p>
        {searchProviders.map((provider) => (
          <label
            key={provider.id}
            className={cn(
              "flex items-start gap-2 rounded-xl border p-3 cursor-pointer transition-all",
              provider.enabled
                ? provider.recommended
                  ? "border-emerald-500/40 bg-emerald-500/5 ring-1 ring-emerald-500/20"
                  : "border-primary/30 bg-primary/5 ring-1 ring-primary/20"
                : "border-border bg-card hover:bg-accent",
            )}
          >
            <input
              type="checkbox"
              checked={provider.enabled}
              onChange={() => toggleSearchProvider(provider.id)}
              className="peer sr-only"
            />
            <span
              aria-hidden="true"
              className={cn(
                "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border-2 peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-background",
                provider.enabled
                  ? provider.recommended
                    ? "border-emerald-500 bg-emerald-500 text-white"
                    : "border-primary bg-primary text-primary-foreground"
                  : "border-muted-foreground/30",
              )}
            >
              {provider.enabled && (
                <Check className="h-3 w-3" strokeWidth={3} />
              )}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[13px] font-medium text-foreground">
                  {provider.name}
                </span>
                {provider.recommended && (
                  <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-500">
                    {t("setup.search.recommended")}
                  </span>
                )}
              </span>
              <span className="mt-1 block text-[12px] text-muted-foreground">
                {t(
                  provider.local ? "setup.search.local" : "setup.search.remote",
                )}
                {provider.id === "degoog" && ` · ${t("setup.search.degoog")}`}
                {provider.id === "google" && ` · ${t("setup.search.google")}`}
              </span>
            </span>
          </label>
        ))}
        {!searchProvidersLoaded && (
          <button
            onClick={() => void loadSearchProviders()}
            className="text-sm text-primary"
          >
            {t(searchError || "setup.search.loading")}
          </button>
        )}
      </div>

      <div className="flex items-center justify-between mt-6">
        <button
          onClick={() => setStep("hardware")}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-[13px] text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
        >
          <ChevronLeft className="w-4 h-4 rtl:rotate-180" />
          {t("setup.back")}
        </button>
        <button
          onClick={() => setStep("review")}
          disabled={!searchProvidersLoaded}
          className="flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground font-medium text-[13px] hover:bg-primary/90 transition-colors"
        >
          {t("setup.continue")}
          <ChevronRight className="w-4 h-4 rtl:rotate-180" />
        </button>
      </div>
    </div>
  );
}

function ModuleSetupCard({
  module,
  enabled,
  available,
  canToggle,
  onToggle,
  selectedProfile,
}: {
  module: SetupModule;
  enabled: boolean;
  available: boolean;
  canToggle: boolean;
  onToggle: () => void;
  selectedProfile: string;
}) {
  // Compute the exact model size for the selected profile
  // For optional modules: use profile_models[selectedProfile] to get model sizes
  // For required modules: models come from profiles.yml (shown in profile card)
  const profileModels = module.profile_models?.[selectedProfile] ?? [];
  const exactSize =
    profileModels.length > 0
      ? profileModels.map((m) => m.size).join(" + ")
      : null;

  return (
    <div
      className={cn(
        "rounded-xl border p-4 transition-all",
        !available
          ? "border-border/30 bg-card/50 opacity-50"
          : enabled
            ? "border-primary/20 bg-primary/5"
            : "border-border bg-card",
      )}
    >
      <div className="flex items-start gap-3">
        <div
          className={cn(
            "shrink-0 w-10 h-10 rounded-lg flex items-center justify-center",
            enabled
              ? "bg-primary/10 text-primary"
              : "bg-secondary text-muted-foreground",
          )}
        >
          <ModuleIcon icon={module.icon} className="w-5 h-5" />
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="text-[14px] font-medium text-foreground">
                {serverText(`modules.${module.name}.label`, module.label)}
              </span>
              {module.required && (
                <span className="text-[11px] px-1.5 py-0.5 rounded-full bg-primary/10 text-primary font-medium">
                  {t("modules.required")}
                </span>
              )}
            </div>
            {canToggle && (
              <button
                onClick={onToggle}
                role="switch"
                aria-checked={enabled}
                aria-label={serverText(
                  `modules.${module.name}.label`,
                  module.label,
                )}
                className={cn(
                  "relative w-10 h-5.5 rounded-full transition-colors shrink-0",
                  enabled ? "bg-primary" : "bg-secondary",
                )}
              >
                <div
                  className={cn(
                    "absolute start-0 top-0.5 w-4.5 h-4.5 rounded-full bg-white transition-transform shadow-sm",
                    enabled
                      ? "translate-x-5 rtl:-translate-x-5"
                      : "translate-x-0.5 rtl:-translate-x-0.5",
                  )}
                />
              </button>
            )}
            {module.required && (
              <div className="flex items-center gap-1 text-emerald-500">
                <Check className="w-4 h-4" />
              </div>
            )}
          </div>
          <p className="text-[12px] text-muted-foreground mt-1 leading-relaxed">
            {serverText(
              `modules.${module.name}.description`,
              module.description,
            )}
          </p>
          <div className="flex items-center gap-3 mt-2">
            {!available && (
              <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground/80">
                <AlertTriangle className="w-3 h-3" />
                {t("setup.modules.unavailable")}
              </span>
            )}
            {available && exactSize && (
              <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground/80">
                <Download className="w-3 h-3" />
                {t("setup.modules.size", { size: exactSize })}
              </span>
            )}
            {available && !exactSize && module.estimated_size && (
              <span className="text-[11px] text-muted-foreground/80">
                {t("modules.estimatedSize")}:{" "}
                {serverText(
                  `modules.${module.name}.estimated_size`,
                  module.estimated_size,
                )}
              </span>
            )}
          </div>
          {/* Show model details for optional modules */}
          {available && !module.required && profileModels.length > 0 && (
            <div className="flex flex-wrap gap-1 mt-2">
              {profileModels.map((m) => (
                <span
                  key={m.id}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-secondary text-[11px] text-muted-foreground"
                >
                  {m.description || m.id}
                  <span dir="ltr" className="text-muted-foreground/70">
                    {m.size}
                  </span>
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Review Step ──────────────────────────────────────────────────

function ReviewStep() {
  const setStep = useSetupStore((s) => s.setStep);
  const selectedProfile = useSetupStore((s) => s.selectedProfile);
  const profiles = useSetupStore((s) => s.profiles);
  const modules = useSetupStore((s) => s.modules);
  const enabledModules = useSetupStore((s) => s.enabledModules);
  const searchProviders = useSetupStore((s) => s.searchProviders);
  const applySetup = useSetupStore((s) => s.applySetup);
  const isApplying = useSetupStore((s) => s.isApplying);
  const error = useSetupStore((s) => s.error);

  const profile = profiles[selectedProfile];
  const enabledModuleObjs = modules.filter((m) =>
    enabledModules.includes(m.name),
  );

  const handleApply = useCallback(async () => {
    const success = await applySetup();
    if (success) {
      setStep("installing");
    }
  }, [applySetup, setStep]);

  return (
    <div className="py-4">
      <h3 className="text-[16px] font-semibold text-foreground mb-1">
        {t("setup.review.title")}
      </h3>
      <p className="text-[13px] text-muted-foreground mb-5">
        {t("setup.review.subtitle")}
      </p>

      {/* Profile review */}
      <div className="rounded-xl border border-border bg-card p-4 mb-3">
        <p className="text-[11px] text-muted-foreground/70 uppercase tracking-wider mb-1">
          {t("setup.review.profile")}
        </p>
        <p className="text-[14px] font-medium text-foreground">
          {serverText(
            `profiles.${selectedProfile}.label`,
            profile?.label ?? selectedProfile,
          )}
        </p>
        <p className="text-[12px] text-muted-foreground">
          {serverText(
            `profiles.${selectedProfile}.description`,
            profile?.description ?? "",
          )}
        </p>
      </div>

      {/* Modules review */}
      <div className="rounded-xl border border-border bg-card p-4 mb-3">
        <p className="text-[11px] text-muted-foreground/70 uppercase tracking-wider mb-2">
          {t("setup.review.modules")}
        </p>
        <div className="space-y-2">
          {enabledModuleObjs.map((mod) => (
            <div key={mod.name} className="flex items-center gap-2">
              <ModuleIcon
                icon={mod.icon}
                className="w-4 h-4 text-primary shrink-0"
              />
              <span className="text-[13px] text-foreground">
                {serverText(`modules.${mod.name}.label`, mod.label)}
              </span>
              {mod.required && (
                <span className="text-[11px] px-1.5 py-0.5 rounded-full bg-primary/10 text-primary font-medium">
                  {t("modules.required")}
                </span>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Models to download */}
      <div className="rounded-xl border border-border bg-card p-4 mb-3">
        <p className="text-[11px] text-muted-foreground/70 uppercase tracking-wider mb-2">
          {t("setup.review.models")}
        </p>
        <div className="space-y-1.5">
          {profile?.models.map((m) => (
            <div key={m.id} className="flex items-center gap-2">
              <Download className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
              <span className="text-[12px] text-foreground">
                {m.description || m.id}
              </span>
              <span className="text-[11px] text-muted-foreground/70 ms-auto">
                <bdi dir="ltr">{m.size}</bdi>
              </span>
            </div>
          ))}
          {enabledModuleObjs
            .filter((m) => !m.required)
            .flatMap((mod) => mod.profile_models?.[selectedProfile] ?? [])
            .map((m) => (
              <div key={m.id} className="flex items-center gap-2">
                <Download className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                <span className="text-[12px] text-foreground">
                  {m.description || m.id}
                </span>
                <span className="text-[11px] text-muted-foreground/70 ms-auto">
                  <bdi dir="ltr">{m.size}</bdi>
                </span>
              </div>
            ))}
          {profile?.lens_models?.map((model) => (
            <div key={model.id} className="flex items-center gap-2">
              <Image className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
              <span className="text-[12px] text-foreground">{model.id}</span>
              <span className="text-[11px] text-muted-foreground/70 ms-auto">
                <bdi dir="ltr">{modelBytes(model.size)}</bdi>
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="my-4 text-[13px]">
        <span className="text-muted-foreground">
          {t("setup.search.title")}:{" "}
        </span>
        {searchProviders
          .filter((p) => p.enabled)
          .map((p) => p.name)
          .join(", ") || t("setup.search.none")}
      </div>

      {error && (
        <div className="rounded-xl border border-red-500/20 bg-red-500/5 p-3 mb-3">
          <p className="text-[12px] text-red-500">{t(error)}</p>
        </div>
      )}

      <div className="flex items-center justify-between mt-6">
        <button
          onClick={() => setStep("modules")}
          className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-[13px] text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
        >
          <ChevronLeft className="w-4 h-4 rtl:rotate-180" />
          {t("setup.back")}
        </button>
        <button
          onClick={handleApply}
          disabled={isApplying}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground font-medium text-[13px] hover:bg-primary/90 transition-colors disabled:opacity-50"
        >
          {isApplying ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              {t("setup.review.applying")}
            </>
          ) : (
            <>
              <Download className="w-4 h-4" />
              {t("setup.review.apply")}
            </>
          )}
        </button>
      </div>
    </div>
  );
}

// ─── Installing Step ──────────────────────────────────────────────

/** Provider icon for a setup row — voice artifacts get distinct icons
 *  (ASR = speaker, TTS = waveform, runtime = package); ollama models keep
 *  the previous neutral look. */
function PullRowIcon({ row }: { row: PullRow }) {
  if (
    row.kind === "lens_model" ||
    row.kind === "image_model" ||
    row.kind === "video_model"
  ) {
    return <Image className="w-3.5 h-3.5 text-primary shrink-0" />;
  }
  if (row.kind === "voice_model" || row.provider === "qwen3-asr") {
    return <Volume2 className="w-3.5 h-3.5 text-primary shrink-0" />;
  }
  if (row.provider === "pocket-tts") {
    return <AudioLines className="w-3.5 h-3.5 text-primary shrink-0" />;
  }
  if (row.kind === "voice_runtime") {
    return <Package className="w-3.5 h-3.5 text-primary shrink-0" />;
  }
  return <Bot className="w-3.5 h-3.5 text-muted-foreground/80 shrink-0" />;
}

/** Provider label for voice rows (ASR model / TTS model / Voice runtime). */
function pullRowProviderLabel(row: PullRow): string | null {
  if (row.kind === "image_model") return t("setup.installing.imageGeneration");
  if (row.kind === "video_model") return t("setup.installing.videoGeneration");
  if (row.kind === "lens_model") return "Lens";
  if (row.provider === "qwen3-asr" || row.kind === "voice_model") {
    // Distinguish ASR vs TTS by provider when possible.
    if (row.provider === "pocket-tts") return t("setup.voice.provider.tts");
    return t("setup.voice.provider.asr");
  }
  if (row.provider === "pocket-tts") return t("setup.voice.provider.tts");
  if (row.kind === "voice_runtime") return t("setup.voice.provider.runtime");
  return null;
}

/** One install row of the unified list (ollama models + voice models +
 *  voice runtimes). Real percent bar when pull_progress provides one;
 *  indeterminate animated bar + streamed status/output text when only
 *  pull_status events arrive (NO fake percentages); done rows with a
 *  check mark (incl. "already installed"); error rows with retry hint. */
function HuggingFaceConnect({ pocket }: { pocket: boolean }) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [connected, setConnected] = useState(false);
  return (
    <Dialog>
      <DialogTrigger className="mt-2 rounded-md border border-border px-3 py-1.5 text-xs hover:bg-accent">
        {t("setup.huggingface.title")}
      </DialogTrigger>
      <DialogContent className="max-h-[85dvh] overflow-y-auto text-start">
        <DialogTitle className="font-semibold">
          {t("setup.huggingface.title")}
        </DialogTitle>
        <DialogDescription className="mt-2 text-sm text-muted-foreground">
          {t("setup.huggingface.description")}
        </DialogDescription>
        {pocket && (
          <p className="mt-3 text-sm">
            <a
              className="underline"
              href="https://huggingface.co/kyutai/pocket-tts"
              target="_blank"
              rel="noopener noreferrer"
            >
              {t("setup.huggingface.openPocket")}
            </a>
            {" — "}
            {t("setup.huggingface.openPocketHelp")}
          </p>
        )}
        <p className="mt-3 text-sm">
          <a
            className="underline"
            href="https://huggingface.co/settings/tokens/new?tokenType=read"
            target="_blank"
            rel="noopener noreferrer"
          >
            {t("setup.huggingface.createToken")}
          </a>
          {" — "}
          {t("setup.huggingface.createTokenHelp")}
        </p>
        <form
          className="mt-4 space-y-3"
          onSubmit={async (event) => {
            event.preventDefault();
            setBusy(true);
            setError("");
            try {
              const response = await fetch("/api/setup/huggingface", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ token }),
              });
              const result = await response.json();
              if (!response.ok)
                throw new Error(
                  typeof result.detail === "string"
                    ? result.detail
                    : t("setup.huggingface.failed"),
                );
              setToken("");
              setConnected(true);
            } catch (cause) {
              setError(errorText(cause, t("setup.huggingface.failed")));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label className="block text-sm">
            {t("setup.huggingface.token")}
            <input
              type="password"
              autoComplete="off"
              value={token}
              onChange={(event) => {
                setToken(event.target.value);
                setConnected(false);
              }}
              placeholder="hf_…"
              className="mt-1 w-full rounded-md border border-border bg-background p-2"
            />
          </label>
          {error && (
            <p role="alert" className="text-sm text-red-500">
              {error}
            </p>
          )}
          {connected && (
            <p role="status" className="text-sm text-emerald-500">
              {t("setup.huggingface.connected", {
                action: t("setup.installing.retry"),
              })}
            </p>
          )}
          <button
            type="submit"
            disabled={busy || !token.trim()}
            className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
          >
            {t(
              busy
                ? "setup.huggingface.connecting"
                : "setup.huggingface.connect",
            )}
          </button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function InstallError({ row }: { row: PullRow }) {
  const raw = row.error || t("setup.installing.unfinished");
  const auth = /401|403|expired|authentication|gated|access approval/i.test(
    raw,
  );
  const message = auth
    ? t("setup.installing.authError")
    : /timeout|timed out|connection|network/i.test(raw)
      ? t("setup.installing.networkError")
      : row.kind === "lens_model"
        ? raw
        : t("setup.installing.modelError");
  return (
    <div className="mt-2 text-xs space-y-2">
      <p className="text-red-500 break-words">{message}</p>
      {auth && <HuggingFaceConnect pocket={row.provider === "pocket-tts"} />}
      <details className="text-muted-foreground">
        <summary className="cursor-pointer">
          {t("setup.installing.details")}
        </summary>
        <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-all text-[11px]">
          {row.errorDetails || raw}
        </pre>
      </details>
    </div>
  );
}

function InstallRow({ row }: { row: PullRow }) {
  const providerLabel = pullRowProviderLabel(row);
  const isVoice = row.kind === "voice_model" || row.kind === "voice_runtime";

  return (
    <div
      className={cn(
        "rounded-lg border px-2.5 py-2",
        row.status === "error"
          ? "border-red-500/30 bg-red-500/5"
          : row.status === "done"
            ? "border-emerald-500/20 bg-emerald-500/5"
            : "border-border/60 bg-secondary/30",
      )}
    >
      <div className="flex items-center gap-2">
        <PullRowIcon row={row} />
        <span className="text-[11.5px] font-medium text-foreground truncate flex-1">
          {row.model}
        </span>
        {/* Provider chip for voice artifacts */}
        {providerLabel && (
          <span
            className={cn(
              "text-[10.5px] px-1.5 py-0.5 rounded-full shrink-0 uppercase tracking-wide",
              isVoice
                ? "bg-primary/10 text-primary"
                : "bg-secondary text-muted-foreground",
            )}
          >
            {providerLabel}
          </span>
        )}
        {/* Terminal state indicator */}
        {row.status === "done" && (
          <span className="flex items-center gap-1 shrink-0">
            <Check className="w-3.5 h-3.5 text-emerald-500" />
            {row.alreadyInstalled && (
              <span className="text-[9.5px] text-muted-foreground/70">
                {t("setup.installing.alreadyInstalled")}
              </span>
            )}
          </span>
        )}
        {row.status === "error" && (
          <AlertTriangle className="w-3.5 h-3.5 text-red-500 shrink-0" />
        )}
        {/* Live percentage when real numbers arrive */}
        {row.status === "running" && row.hasPercent && (
          <span className="text-[11px] font-medium text-foreground shrink-0">
            {row.percent ?? 0}%
          </span>
        )}
      </div>

      {/* Progress bar — real percent when available, indeterminate
          animated bar otherwise (never a fake percentage). */}
      {row.status === "running" && (
        <div className="mt-1.5 w-full h-1.5 bg-secondary rounded-full overflow-hidden">
          {row.hasPercent ? (
            <div
              className="h-full bg-primary/70 rounded-full transition-all duration-200"
              style={{ width: `${row.percent ?? 0}%` }}
            />
          ) : (
            <div className="h-full w-full rounded-full voice-indeterminate-bar text-primary/50" />
          )}
        </div>
      )}

      {/* Streamed status / output text (pull_status events) */}
      {row.status === "running" && (row.statusText || row.outputText) && (
        <p className="mt-1.5 text-[11px] text-muted-foreground/70 truncate">
          {row.outputText || row.statusText}
        </p>
      )}

      {row.status === "error" && <InstallError row={row} />}
    </div>
  );
}

function InstallingStep() {
  const pullModels = useSetupStore((s) => s.pullModels);
  const isPulling = useSetupStore((s) => s.isPulling);
  const pullProgress = useSetupStore((s) => s.pullProgress);
  const completeSetup = useSetupStore((s) => s.completeSetup);

  useEffect(() => {
    if (!isPulling && pullProgress.status !== "done") {
      pullModels();
    }
  }, []);

  // Completion gate: the backend's `pull_all_done` (status === "done")
  // fires only after every artifact — including voice models and voice
  // runtimes — reached a terminal state (pull_done or pull_error). We
  // additionally verify on the frontend that every known row is terminal
  // before finishing. Failed downloads stay here until the user retries
  // or explicitly continues with the models that are installed.
  const allRowsTerminal =
    pullProgress.rows.length === 0 ||
    pullProgress.rows.every((r) => r.status === "done" || r.status === "error");

  useEffect(() => {
    if (
      pullProgress.status === "done" &&
      !isPulling &&
      allRowsTerminal &&
      pullProgress.errors.length === 0
    ) {
      const timer = setTimeout(() => {
        completeSetup();
      }, 1000);
      return () => clearTimeout(timer);
    }
  }, [
    pullProgress.status,
    isPulling,
    allRowsTerminal,
    pullProgress.errors.length,
  ]);

  const totalPercent =
    pullProgress.totalModels > 0
      ? Math.round(
          (pullProgress.completed.length / pullProgress.totalModels) * 100,
        )
      : 0;

  const showRows = pullProgress.rows.length > 0;

  return (
    <div className="py-8">
      <div className="flex flex-col items-center text-center">
        <div className="w-16 h-16 rounded-2xl bg-primary/10 flex items-center justify-center mb-6">
          <Download className="w-8 h-8 text-primary animate-bounce" />
        </div>
        <h3 className="text-[18px] font-semibold text-foreground mb-2">
          {t("setup.installing.title")}
        </h3>
        <p className="text-[13px] text-muted-foreground mb-6 max-w-sm">
          {t("setup.installing.subtitle")}
        </p>

        {/* Overall progress — SAME progress for models AND voice deps */}
        <div className="w-full max-w-sm mb-4">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-[12px] text-muted-foreground">
              {t("setup.installing.overallProgress")}
            </span>
            <span className="text-[12px] font-medium text-foreground">
              {pullProgress.completed.length}/{pullProgress.totalModels}{" "}
              {t("setup.installing.completed").toLowerCase()}
            </span>
          </div>
          <div className="w-full h-2 bg-secondary rounded-full overflow-hidden">
            <div
              className="h-full bg-primary rounded-full transition-all duration-300"
              style={{ width: `${totalPercent}%` }}
            />
          </div>
        </div>

        {/* Unified install rows — ollama models + voice models/runtimes */}
        {showRows && (
          <div className="w-full max-w-sm mb-4 space-y-1.5 max-h-64 overflow-y-auto text-start">
            {pullProgress.rows.map((row) => (
              <InstallRow key={row.model} row={row} />
            ))}
          </div>
        )}

        {/* Current model progress (legacy view before any rows arrive,
            and for backends that only emit aggregate progress) */}
        {!showRows && pullProgress.currentModel && isPulling && (
          <div className="w-full max-w-sm mb-4">
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-[12px] text-muted-foreground truncate max-w-50">
                {pullProgress.currentModel}
              </span>
              <span className="text-[12px] font-medium text-foreground">
                {pullProgress.percent}%
              </span>
            </div>
            <div className="w-full h-1.5 bg-secondary rounded-full overflow-hidden">
              <div
                className="h-full bg-primary/60 rounded-full transition-all duration-200"
                style={{ width: `${pullProgress.percent}%` }}
              />
            </div>
          </div>
        )}

        {/* Completed models (compact list, kept for quick scanning) */}
        {!showRows && pullProgress.completed.length > 0 && (
          <div className="w-full max-w-sm mt-2">
            <p className="text-[11px] text-muted-foreground/70 uppercase tracking-wider mb-1">
              {t("setup.installing.completed")}
            </p>
            <div className="space-y-1 max-h-30 overflow-y-auto">
              {pullProgress.completed.map((m) => (
                <div key={m} className="flex items-center gap-1.5">
                  <Check className="w-3 h-3 text-emerald-500 shrink-0" />
                  <span className="text-[11px] text-muted-foreground truncate">
                    {m}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {pullProgress.errors.length > 0 && (
          <div className="w-full max-w-sm mt-3 space-y-3 text-start">
            <p role="alert" className="text-sm text-red-500">
              {t("setup.installing.attention")}
            </p>
            {!showRows && (
              <details>
                <summary>{t("setup.installing.details")}</summary>
                <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all text-xs">
                  {pullProgress.errors.join("\n")}
                </pre>
              </details>
            )}
            {!isPulling && (
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() => pullModels()}
                  className="rounded-md bg-primary px-3 py-2 text-xs text-primary-foreground"
                >
                  {t("setup.installing.retry")}
                </button>
                <button
                  onClick={async () => {
                    await completeSetup();
                  }}
                  className="rounded-md border border-border px-3 py-2 text-xs"
                >
                  {t("setup.installing.continueInstalled")}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Done Step ────────────────────────────────────────────────────

function DoneStep() {
  return (
    <div className="flex flex-col items-center justify-center py-8 text-center">
      <div className="w-16 h-16 rounded-2xl bg-emerald-500/10 flex items-center justify-center mb-6">
        <Check className="w-8 h-8 text-emerald-500" />
      </div>
      <h3 className="text-[20px] font-bold text-foreground mb-2">
        {t("setup.done.title")}
      </h3>
      <p className="text-[13px] text-muted-foreground mb-6 max-w-sm">
        {t("setup.done.subtitle")}
      </p>
      <p className="text-[12px] text-muted-foreground/70 mb-4">
        {t("setup.done.reloading")}
      </p>
      <Loader2 className="w-5 h-5 text-primary animate-spin" />
    </div>
  );
}

// ─── Main SetupWizard ─────────────────────────────────────────────

export function SetupWizard() {
  useT(); // Every step below follows a change of language.
  const step = useSetupStore((s) => s.step);
  const isChecking = useSetupStore((s) => s.isChecking);
  const checkSetupStatus = useSetupStore((s) => s.checkSetupStatus);
  const loadHardwareInfo = useSetupStore((s) => s.loadHardwareInfo);
  const loadProfiles = useSetupStore((s) => s.loadProfiles);
  const loadModules = useSetupStore((s) => s.loadModules);
  const setupComplete = useSetupStore((s) => s.setupComplete);

  const loadError = useSetupStore((s) => s.loadError);
  // The steps in between describe this computer: never guess before it answers.
  const loaded = useSetupStore(
    (s) =>
      s.hardwareInfo !== null &&
      Object.keys(s.profiles).length > 0 &&
      s.modules.length > 0,
  );
  const waiting = !loaded && !["welcome", "installing", "done"].includes(step);

  const load = useCallback(async () => {
    const complete = await checkSetupStatus();
    if (!complete && !useSetupStore.getState().loadError)
      await Promise.all([loadHardwareInfo(), loadProfiles(), loadModules()]);
  }, [checkSetupStatus, loadHardwareInfo, loadProfiles, loadModules]);

  // Load data on mount
  useEffect(() => {
    void load();
  }, [load]);

  // Reload page when setup is complete
  useEffect(() => {
    if (setupComplete) {
      const timer = setTimeout(() => {
        window.location.reload();
      }, 3000);
      return () => clearTimeout(timer);
    }
  }, [setupComplete]);

  if (isChecking) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="w-8 h-8 text-primary animate-spin" />
          <p className="text-[14px] text-muted-foreground">
            {t("setup.checking")}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="h-dvh overflow-y-auto bg-background p-4">
      <div className="w-full max-w-lg mx-auto py-6">
        {/* Header */}
        <div className="flex items-center justify-center mb-6">
          <StepIndicator current={step} />
        </div>

        {/* Content card */}
        <div className="bg-card border border-border rounded-2xl shadow-2xl p-6">
          {loadError && !loaded && (
            <LoadError error={loadError} onRetry={load} />
          )}
          {waiting && !loadError && (
            <Loader2 className="mx-auto my-10 h-6 w-6 animate-spin text-primary" />
          )}
          {step === "welcome" && <WelcomeStep />}
          {!waiting && step === "prerequisites" && <PrerequisitesStep />}
          {!waiting && step === "hardware" && <HardwareStep />}
          {!waiting && step === "modules" && <ModulesStep />}
          {!waiting && step === "review" && <ReviewStep />}
          {step === "installing" && <InstallingStep />}
          {step === "done" && <DoneStep />}
        </div>
      </div>
    </div>
  );
}
