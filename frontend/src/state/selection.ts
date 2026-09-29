// Catalog selection ("basket"): any number of catalog entries, of any kind, picked for a blend or a project.
// Kept per viewer in localStorage (a convenience only - the app works without it).

import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

export interface SelectedEntry {
  id: string;
  name: string;
  category: string;
  phase: string;
  ready?: boolean;
}

interface SelectionState {
  items: SelectedEntry[];
  add: (e: SelectedEntry | SelectedEntry[]) => void;
  remove: (id: string) => void;
  toggle: (e: SelectedEntry) => void;
  clear: () => void;
  has: (id: string) => boolean;
}

const safeStorage = createJSONStorage(() => {
  try {
    const s = window.localStorage;
    s.getItem("apb.probe");
    return s;
  } catch {
    const mem = new Map<string, string>();
    return { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => void mem.set(k, v), removeItem: (k) => void mem.delete(k) };
  }
});

export const MAX_SELECTION = 100;

export const useSelection = create<SelectionState>()(persist((set, get) => ({
  items: [],
  add: (e) => set((s) => {
    const incoming = Array.isArray(e) ? e : [e];
    const known = new Set(s.items.map((x) => x.id));
    return { items: [...s.items, ...incoming.filter((x) => !known.has(x.id))].slice(0, MAX_SELECTION) };
  }),
  remove: (id) => set((s) => ({ items: s.items.filter((x) => x.id !== id) })),
  toggle: (e) => (get().has(e.id) ? get().remove(e.id) : get().add(e)),
  clear: () => set({ items: [] }),
  has: (id) => get().items.some((x) => x.id === id),
}), { name: "apb.catalog.selection", storage: safeStorage, partialize: (s) => ({ items: s.items }) }));
