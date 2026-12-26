import { create } from "zustand";
import {
  fetchSetupStatus,
  fetchHardwareInfo,
  fetchSetupProfiles,
  fetchSetupModules,
  applySetup as apiApplySetup,
  pullSetupModels as apiPullModels,
  completeSetup as apiCompleteSetup,
  type HardwareInfo,
  type SetupProfile,
  type SetupModule,
  type PullModelEvent,
  fetchSearchProviders,
  type SearchProviderChoice,
} from "@/api/setupClient";

// ─── Types ───────────────────────────────────────────────────────

export type SetupStep =
  | "welcome"
  | "prerequisites"
  | "hardware"
  | "modules"
  | "review"
  | "installing"
  | "done";

/** Provider of a setup artifact (models + voice models + runtimes). */
export type PullProvider = NonNullable<PullModelEvent["provider"]>;

/** Kind of a setup artifact — ollama LLM models, voice models (ASR/TTS)
 *  or voice runtime packages (ffmpeg & co). */
export type PullKind = NonNullable<PullModelEvent["kind"]>;

/** Per-row install state — unified list covering ollama models AND voice
 *  models/runtimes (ASR, TTS, runtime packages). */
export interface PullRow {
  model: string;
  module?: string;
  provider?: PullProvider;
  kind?: PullKind;
  status: "pending" | "running" | "done" | "error";
  /** Real percentage — only set when the backend sends pull_progress
   *  events with actual percent values (NO fake percentages). */
  percent?: number;
  /** Whether real percentages have been received for this row. */
  hasPercent: boolean;
  /** Latest streamed status text (pull_status events). */
  statusText?: string;
  /** Latest streamed output text (pull_status events). */
  outputText?: string;
  error?: string;
  errorDetails?: string;
  /** pull_done with already_installed — the artifact was present. */
  alreadyInstalled?: boolean;
}

export interface PullProgress {
  currentModel: string;
  currentModule: string;
  currentIndex: number;
  totalModels: number;
  percent: number;
  status: string;
  errors: string[];
  completed: string[];
  rows: PullRow[];
}

// ─── Store ───────────────────────────────────────────────────────

interface SetupState {
  // Setup status
  setupComplete: boolean;
  isChecking: boolean;

  // Current step
  step: SetupStep;

  // Hardware info
  hardwareInfo: HardwareInfo | null;
  isLoadingHardware: boolean;

  // Profiles
  profiles: Record<string, SetupProfile>;
  isLoadingProfiles: boolean;
  selectedProfile: string;

  // Modules
  modules: SetupModule[];
  isLoadingModules: boolean;
  enabledModules: string[];
  searchProviders: SearchProviderChoice[];
  searchProvidersLoaded: boolean;

  // Model pulling
  isApplying: boolean;
  isPulling: boolean;
  pullProgress: PullProgress;

  // Error state
  error: string | null;
  /** Why the status, hardware, profiles or modules could not be loaded. */
  loadError: string | null;

  // Actions
  checkSetupStatus: () => Promise<boolean>;
  loadHardwareInfo: () => Promise<void>;
  loadProfiles: () => Promise<void>;
  loadModules: () => Promise<void>;
  setSelectedProfile: (profile: string) => void;
  toggleModule: (name: string) => void;
  loadSearchProviders: () => Promise<void>;
  toggleSearchProvider: (id: string) => void;
  setStep: (step: SetupStep) => void;
  applySetup: () => Promise<boolean>;
  pullModels: () => Promise<boolean>;
  completeSetup: () => Promise<void>;
  setError: (error: string | null) => void;
  reset: () => void;
}

const initialPullProgress: PullProgress = {
  currentModel: "",
  currentModule: "",
  currentIndex: 0,
  totalModels: 0,
  percent: 0,
  status: "",
  errors: [],
  completed: [],
  rows: [],
};

/** Find-or-create a row by model name inside a pullProgress update. */
function upsertRow(
  rows: PullRow[],
  model: string,
  patch: Partial<PullRow>,
): PullRow[] {
  const idx = rows.findIndex((r) => r.model === model);
  if (idx === -1) {
    return [...rows, { model, status: "running", hasPercent: false, ...patch }];
  }
  const next = [...rows];
  next[idx] = { ...next[idx], ...patch };
  return next;
}

export const useSetupStore = create<SetupState>((set, get) => ({
  setupComplete: false,
  isChecking: true,
  step: "welcome",
  hardwareInfo: null,
  isLoadingHardware: false,
  profiles: {},
  isLoadingProfiles: false,
  selectedProfile: "cpu_small",
  modules: [],
  isLoadingModules: false,
  enabledModules: ["assistant"],
  searchProviders: [],
  searchProvidersLoaded: false,
  isApplying: false,
  isPulling: false,
  pullProgress: { ...initialPullProgress },
  error: null,
  loadError: null,

  checkSetupStatus: async () => {
    set({ isChecking: true, loadError: null });
    try {
      const status = await fetchSetupStatus();
      set({ setupComplete: status.setup_complete, isChecking: false });
      return status.setup_complete;
    } catch (error) {
      set({ isChecking: false, loadError: (error as Error).message });
      return false;
    }
  },

  loadHardwareInfo: async () => {
    set({ isLoadingHardware: true, loadError: null });
    try {
      const info = await fetchHardwareInfo();
      set((s) => ({
        hardwareInfo: info,
        // Checking again keeps the profile the user picked.
        selectedProfile: s.hardwareInfo
          ? s.selectedProfile
          : info.recommended_profile,
        isLoadingHardware: false,
      }));
    } catch (error) {
      set({ isLoadingHardware: false, loadError: (error as Error).message });
    }
  },

  loadProfiles: async () => {
    set({ isLoadingProfiles: true });
    try {
      const profiles = await fetchSetupProfiles();
      set({ profiles, isLoadingProfiles: false });
    } catch (error) {
      set({ isLoadingProfiles: false, loadError: (error as Error).message });
    }
  },

  loadModules: async () => {
    set({ isLoadingModules: true });
    try {
      const modules = await fetchSetupModules();
      // Auto-enable required modules
      const enabled = modules.filter((m) => m.required).map((m) => m.name);
      set({ modules, enabledModules: enabled, isLoadingModules: false });
    } catch (error) {
      set({ isLoadingModules: false, loadError: (error as Error).message });
    }
  },

  setSelectedProfile: (profile) => set({ selectedProfile: profile }),

  loadSearchProviders: async () => {
    if (get().searchProvidersLoaded) return;
    try {
      const providers = await fetchSearchProviders();
      // A StrictMode remount must not overwrite a user's choices.
      if (!get().searchProvidersLoaded)
        set({
          searchProviders: providers,
          searchProvidersLoaded: true,
          error: null,
        });
    } catch {
      set({ error: "setup.error.search" });
    }
  },

  toggleSearchProvider: (id) =>
    set((state) => ({
      searchProviders: state.searchProviders.map((provider) =>
        provider.id === id
          ? { ...provider, enabled: !provider.enabled }
          : provider,
      ),
    })),

  toggleModule: (name) => {
    const state = get();
    const module = state.modules.find((m) => m.name === name);
    if (!module || module.required) return;

    // Check if module is available for the selected profile
    if (!module.availability[state.selectedProfile]) return;

    set({
      enabledModules: state.enabledModules.includes(name)
        ? state.enabledModules.filter((n) => n !== name)
        : [...state.enabledModules, name],
    });
  },

  setStep: (step) => set({ step, error: null }),

  applySetup: async () => {
    const state = get();
    set({ isApplying: true, error: null });
    try {
      const result = await apiApplySetup(
        state.selectedProfile,
        state.enabledModules,
        state.searchProvidersLoaded
          ? Object.fromEntries(
              state.searchProviders.map((p) => [p.id, p.enabled]),
            )
          : undefined,
      );
      if (result) {
        set({ isApplying: false });
        return true;
      }
      set({
        isApplying: false,
        error: "setup.error.apply",
      });
      return false;
    } catch (err) {
      set({ isApplying: false, error: String(err) });
      return false;
    }
  },

  pullModels: async () => {
    // React StrictMode mounts effects twice in development.  The first call
    // flips this synchronously, so the remount must reuse the in-flight
    // installation instead of opening a second SSE stream whose waiting
    // events can overwrite the completed state from the first stream.
    if (get().isPulling) return true;

    const state = get();
    set({
      isPulling: true,
      pullProgress: { ...initialPullProgress },
      error: null,
    });

    const completed: string[] = [];
    const errors: string[] = [];

    const success = await apiPullModels(
      state.selectedProfile,
      state.enabledModules,
      (event: PullModelEvent) => {
        const evt = event.event;

        if (evt === "pull_start_all") {
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              totalModels: event.total ?? 0,
            },
          }));
        } else if (evt === "pull_start") {
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              currentModel: event.model ?? "",
              currentModule: event.module ?? "",
              currentIndex: event.index ?? 0,
              status: "pulling",
              rows: upsertRow(s.pullProgress.rows, event.model ?? "", {
                module: event.module,
                provider: event.provider,
                kind: event.kind,
                status: "running",
              }),
            },
          }));
        } else if (evt === "pull_progress") {
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              percent: event.percent ?? 0,
              status: event.status ?? "pulling",
              rows:
                event.model != null
                  ? upsertRow(s.pullProgress.rows, event.model, {
                      percent: event.percent ?? 0,
                      hasPercent: true,
                    })
                  : s.pullProgress.rows,
            },
          }));
        } else if (evt === "pull_status") {
          // Streamed status/output lines WITHOUT percentages — typical for
          // voice model/runtime installs (pip, HF downloads). The row keeps
          // an indeterminate animated bar (no fake percentages).
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              rows:
                event.model != null
                  ? upsertRow(s.pullProgress.rows, event.model, {
                      provider: event.provider,
                      kind: event.kind,
                      statusText: event.status,
                      outputText: event.output,
                    })
                  : s.pullProgress.rows,
            },
          }));
        } else if (evt === "pull_done") {
          completed.push(event.model ?? "");
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              completed: [...completed],
              percent: 100,
              rows: upsertRow(s.pullProgress.rows, event.model ?? "", {
                status: "done",
                percent: 100,
                hasPercent: true,
                alreadyInstalled: event.already_installed ?? false,
              }),
            },
          }));
        } else if (evt === "pull_error") {
          errors.push(`${event.model}: ${event.error}`);
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              errors: [...errors],
              rows: upsertRow(s.pullProgress.rows, event.model ?? "", {
                status: "error",
                error: event.error,
                errorDetails: event.error_details,
              }),
            },
          }));
        } else if (evt === "pull_all_done") {
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              percent: 100,
              status: "done",
            },
          }));
        } else if (evt === "setup_error") {
          set((s) => ({
            pullProgress: {
              ...s.pullProgress,
              errors: [
                ...s.pullProgress.errors,
                event.error ?? "Unknown error",
              ],
            },
          }));
        }
      },
    );

    set({ isPulling: false });
    return success;
  },

  completeSetup: async () => {
    set({ error: null });
    if (await apiCompleteSetup()) set({ setupComplete: true, step: "done" });
    else set({ error: "setup.error.complete" });
  },

  setError: (error) => set({ error }),

  reset: () =>
    set({
      step: "welcome",
      error: null,
      searchProviders: [],
      searchProvidersLoaded: false,
      pullProgress: { ...initialPullProgress },
    }),
}));
