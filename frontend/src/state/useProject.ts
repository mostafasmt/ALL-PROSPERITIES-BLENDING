// Hooks for data scoped to the current project.

import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { MaterialDoc, MaterialSummary, ScenarioDTO } from "../api/types";
import { useApp } from "./AppContext";

export function useMaterials(full = false) {
  const { project, handleError } = useApp();
  const [materials, setMaterials] = useState<MaterialSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const reload = useCallback(async () => {
    if (!project) return setMaterials([]);
    setLoading(true);
    try {
      setMaterials(await api.get<MaterialSummary[]>(`/projects/${project.id}/materials${full ? "?full=true" : ""}`));
    } catch (e) {
      handleError(e);
    } finally {
      setLoading(false);
    }
  }, [project, full, handleError]);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { materials, loading, reload };
}

export function useScenarios(kind?: string) {
  const { project, handleError } = useApp();
  const [scenarios, setScenarios] = useState<ScenarioDTO[]>([]);
  const reload = useCallback(async () => {
    if (!project) return setScenarios([]);
    try {
      const all = await api.get<ScenarioDTO[]>(`/projects/${project.id}/scenarios`);
      setScenarios(kind ? all.filter((s) => s.kind === kind) : all);
    } catch (e) {
      handleError(e);
    }
  }, [project, kind, handleError]);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { scenarios, reload };
}

export async function fetchMaterial(projectId: string, key: string): Promise<MaterialDoc> {
  const m = await api.get<MaterialSummary>(`/projects/${projectId}/materials/${encodeURIComponent(key)}`);
  return m.data as MaterialDoc;
}
