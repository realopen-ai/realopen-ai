import { create } from "zustand";
import {
  fetchMemories as apiFetchMemories,
  fetchMemoryCategories as apiFetchCategories,
  addMemory as apiAddMemory,
  updateMemory as apiUpdateMemory,
  deleteMemory as apiDeleteMemory,
  pinMemory as apiPinMemory,
  searchMemories as apiSearchMemories,
  auditMemories as apiAuditMemories,
  type MemoryItem,
  type CategoryCount,
} from "@/api/memoryClient";

// ─── Store ───────────────────────────────────────────────────────

interface MemoryState {
  memories: MemoryItem[];
  categories: CategoryCount[];
  isLoading: boolean;
  /** Why the list or the search failed, as the server or browser said it. */
  loadError: string | null;
  searchError: string | null;
  isSearching: boolean;
  isAuditing: boolean;
  activeCategory: string; // "all" or a specific category
  searchQuery: string;
  searchResults: MemoryItem[];
  isExtracting: boolean; // true when background extraction is happening
  lastExtraction: { count: number; timestamp: number } | null;

  // Actions
  loadMemories: () => Promise<void>;
  loadCategories: () => Promise<void>;
  addMemory: (
    text: string,
    category: string,
  ) => Promise<"saved" | "duplicate" | "failed">;
  /** False when the change could not be saved. */
  updateMemory: (
    id: string,
    text: string,
    category?: string,
  ) => Promise<boolean>;
  deleteMemory: (id: string) => Promise<boolean>;
  pinMemory: (id: string, pinned: boolean) => Promise<boolean>;
  searchMemories: (query: string, category?: string) => Promise<void>;
  setActiveCategory: (category: string) => void;
  clearSearch: () => void;
  /** How many duplicates were removed, or null when tidying failed. */
  auditMemories: () => Promise<number | null>;
  setExtracting: (extracting: boolean) => void;
  setLastExtraction: (count: number) => void;
  clearLastExtraction: () => void;
}

// A slower, older answer must not replace the one for the current choice.
let loadVersion = 0;
let searchVersion = 0;

export const useMemoryStore = create<MemoryState>((set, get) => ({
  memories: [],
  categories: [],
  isLoading: false,
  loadError: null,
  searchError: null,
  isSearching: false,
  isAuditing: false,
  activeCategory: "all",
  searchQuery: "",
  searchResults: [],
  isExtracting: false,
  lastExtraction: null,

  loadMemories: async () => {
    const version = ++loadVersion;
    set({ isLoading: true });
    try {
      const category =
        get().activeCategory === "all" ? undefined : get().activeCategory;
      const memories = await apiFetchMemories(category);
      if (version === loadVersion)
        set({ memories, loadError: null, isLoading: false });
    } catch (error) {
      if (version === loadVersion)
        set({
          memories: [],
          loadError: (error as Error).message,
          isLoading: false,
        });
    }
  },

  loadCategories: async () => {
    try {
      const categories = await apiFetchCategories();
      set({ categories });
    } catch {
      /* ignore */
    }
  },

  addMemory: async (text, category) => {
    const memory = await apiAddMemory(text, category, "user");
    if (memory === "duplicate") return "duplicate";
    if (!memory) return "failed";
    set((s) => ({ memories: [memory, ...s.memories] }));
    await get().loadCategories();
    return "saved";
  },

  updateMemory: async (id, text, category) => {
    if (!(await apiUpdateMemory(id, text, category))) return false;
    const change = (m: MemoryItem) =>
      m.id === id
        ? {
            ...m,
            text,
            ...(category ? { category } : {}),
            updated_at: Date.now(),
          }
        : m;
    set((s) => ({
      memories: s.memories.map(change),
      searchResults: s.searchResults.map(change),
    }));
    return true;
  },

  deleteMemory: async (id) => {
    const { memories, searchResults } = get();
    const memory = memories.find((m) => m.id === id);
    const result = searchResults.find((m) => m.id === id);
    // Optimistically remove
    set((s) => ({
      memories: s.memories.filter((m) => m.id !== id),
      searchResults: s.searchResults.filter((m) => m.id !== id),
    }));
    try {
      if (!(await apiDeleteMemory(id))) {
        // Still on the server: show it again instead of hiding it.
        const restore = (list: MemoryItem[], item?: MemoryItem) =>
          item && !list.some((m) => m.id === id) ? [...list, item] : list;
        set((s) => ({
          memories: restore(s.memories, memory),
          searchResults: restore(s.searchResults, result),
        }));
        return false;
      }
      // Refresh categories
      const categories = await apiFetchCategories();
      set({ categories });
    } catch {
      /* ignore */
    }
    return true;
  },

  pinMemory: async (id, pinned) => {
    // Optimistically update
    set((s) => ({
      memories: s.memories.map((m) => (m.id === id ? { ...m, pinned } : m)),
      searchResults: s.searchResults.map((m) =>
        m.id === id ? { ...m, pinned } : m,
      ),
    }));
    try {
      if (!(await apiPinMemory(id, pinned))) throw new Error("Not pinned");
      return true;
    } catch {
      // Revert on error
      set((s) => ({
        memories: s.memories.map((m) =>
          m.id === id ? { ...m, pinned: !pinned } : m,
        ),
        searchResults: s.searchResults.map((m) =>
          m.id === id ? { ...m, pinned: !pinned } : m,
        ),
      }));
      return false;
    }
  },

  searchMemories: async (query, category) => {
    const version = ++searchVersion;
    set({ isSearching: true, searchQuery: query });
    try {
      const results = await apiSearchMemories(query, category);
      if (version === searchVersion)
        set({ searchResults: results, searchError: null, isSearching: false });
    } catch (error) {
      if (version === searchVersion)
        set({
          searchResults: [],
          searchError: (error as Error).message,
          isSearching: false,
        });
    }
  },

  setActiveCategory: (category) => {
    set({ activeCategory: category });
  },

  clearSearch: () => {
    searchVersion++;
    set({
      searchQuery: "",
      searchResults: [],
      searchError: null,
      isSearching: false,
    });
  },

  auditMemories: async () => {
    set({ isAuditing: true });
    try {
      const result = await apiAuditMemories();
      if (result) {
        // Reload memories and categories after audit
        await get().loadMemories();
        await get().loadCategories();
      }
      return result && result.ok !== false ? result.removed : null;
    } catch {
      return null;
    } finally {
      set({ isAuditing: false });
    }
  },

  setExtracting: (extracting) => {
    set({ isExtracting: extracting });
  },

  setLastExtraction: (count) => {
    set({ lastExtraction: { count, timestamp: Date.now() } });
  },

  clearLastExtraction: () => {
    set({ lastExtraction: null });
  },
}));
