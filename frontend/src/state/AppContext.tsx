// Global application state: reference data, current project, preferences, issues and notifications.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, setActor } from "../api/client";
import type { Issue, PropertyDef, ProjectDTO, RuleDTO, SpecDTO, UnitsDTO } from "../api/types";
import { setLocale } from "../i18n";
import { DEFAULT_PREFS, type UnitPrefs } from "../lib/units";

export interface Prefs {
  units: UnitPrefs;
  theme: "system" | "light" | "dark";
  locale: string;
  actor: string;
}

export interface Toast {
  id: number;
  kind: "info" | "error" | "success";
  text: string;
}

export interface IssueBatch {
  source: string;
  at: string;
  issues: Issue[];
}

interface AppState {
  ready: boolean;
  loadError: string | null;
  properties: PropertyDef[];
  propertyById: Record<string, PropertyDef>;
  units: UnitsDTO;
  specs: SpecDTO[];
  rules: RuleDTO[];
  projects: ProjectDTO[];
  project: ProjectDTO | null;
  selectProject: (id: string | null) => void;
  refreshProjects: () => Promise<void>;
  prefs: Prefs;
  setPrefs: (p: Partial<Prefs>) => void;
  issues: IssueBatch | null;
  reportIssues: (source: string, issues: Issue[]) => void;
  toasts: Toast[];
  notify: (text: string, kind?: Toast["kind"]) => void;
  dismiss: (id: number) => void;
  handleError: (e: unknown) => void;
}

const Ctx = createContext<AppState | null>(null);
const PREFS_KEY = "apb.prefs";
const PROJECT_KEY = "apb.project";

function loadPrefs(): Prefs {
  const base: Prefs = { units: { ...DEFAULT_PREFS }, theme: "system", locale: "en", actor: "" };
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (raw) {
      const p = JSON.parse(raw) as Partial<Prefs>;
      return { ...base, ...p, units: { ...base.units, ...(p.units ?? {}) } };
    }
  } catch {
    /* storage unavailable: defaults */
  }
  return base;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [properties, setProperties] = useState<PropertyDef[]>([]);
  const [units, setUnits] = useState<UnitsDTO>({});
  const [specs, setSpecs] = useState<SpecDTO[]>([]);
  const [rules, setRules] = useState<RuleDTO[]>([]);
  const [projects, setProjects] = useState<ProjectDTO[]>([]);
  const [projectId, setProjectId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(PROJECT_KEY);
    } catch {
      return null;
    }
  });
  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs);
  const [issues, setIssues] = useState<IssueBatch | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);

  const notify = useCallback((text: string, kind: Toast["kind"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((ts) => [...ts.slice(-3), { id, kind, text }]);
    setTimeout(() => setToasts((ts) => ts.filter((x) => x.id !== id)), kind === "error" ? 9000 : 4000);
  }, []);
  const dismiss = useCallback((id: number) => setToasts((ts) => ts.filter((x) => x.id !== id)), []);
  const handleError = useCallback((e: unknown) => {
    if (e instanceof ApiError) notify(`${e.code}: ${e.message}`, "error");
    else notify(String(e), "error");
  }, [notify]);

  const refreshProjects = useCallback(async () => {
    const ps = await api.get<ProjectDTO[]>("/projects");
    setProjects(ps);
    setProjectId((cur) => (cur && ps.some((p) => p.id === cur) ? cur : ps[0]?.id ?? null));
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const [p, u, s, r] = await Promise.all([
          api.get<PropertyDef[]>("/properties"), api.get<UnitsDTO>("/units"), api.get<SpecDTO[]>("/specs"),
          api.get<RuleDTO[]>("/rules"),
        ]);
        setProperties(p);
        setUnits(u);
        setSpecs(s);
        setRules(r);
        await refreshProjects();
        setReady(true);
      } catch (e) {
        setLoadError(e instanceof ApiError ? e.message : String(e));
      }
    })();
  }, [refreshProjects]);

  useEffect(() => {
    try {
      if (projectId) localStorage.setItem(PROJECT_KEY, projectId);
    } catch {
      /* ignore */
    }
  }, [projectId]);

  useEffect(() => {
    setActor(prefs.actor);
    setLocale(prefs.locale);
    const root = document.documentElement;
    if (prefs.theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", prefs.theme);
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch {
      /* ignore */
    }
  }, [prefs]);

  const value = useMemo<AppState>(() => ({
    ready, loadError, properties, units, specs, rules, projects,
    propertyById: Object.fromEntries(properties.map((p) => [p.id, p])),
    project: projects.find((p) => p.id === projectId) ?? null,
    selectProject: setProjectId,
    refreshProjects,
    prefs,
    setPrefs: (p) => setPrefsState((cur) => ({ ...cur, ...p, units: { ...cur.units, ...(p.units ?? {}) } })),
    issues,
    reportIssues: (source, list) => setIssues({ source, at: new Date().toISOString(), issues: list }),
    toasts, notify, dismiss, handleError,
  }), [ready, loadError, properties, units, specs, rules, projects, projectId, refreshProjects, prefs, issues, toasts,
    notify, dismiss, handleError]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp must be used inside AppProvider");
  return v;
}

export { Ctx as AppContext };
export type { AppState };
