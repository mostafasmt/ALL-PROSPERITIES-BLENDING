import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { CalcSummary, ProjectDTO } from "../api/types";
import { Card, EmptyState, Field, Stat, StatusBadge } from "../components/ui";
import { t } from "../i18n";
import { downloadJson } from "../lib/export";
import { fmt, fmtDate } from "../lib/format";
import { useApp } from "../state/AppContext";

export default function Dashboard() {
  const { project, projects, selectProject, refreshProjects, handleError, notify } = useApp();
  const [recent, setRecent] = useState<CalcSummary[]>([]);
  const [name, setName] = useState("");
  const [meta, setMeta] = useState<Record<string, number | string> | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.get<Record<string, number | string>>("/meta").then(setMeta).catch(handleError);
  }, [handleError]);
  useEffect(() => {
    if (!project) return;
    api.get<CalcSummary[]>(`/calculations?project_id=${project.id}&limit=8`).then(setRecent).catch(handleError);
  }, [project, handleError]);

  const create = async () => {
    if (!name.trim()) return;
    try {
      const p = await api.post<ProjectDTO>("/projects", { name: name.trim() });
      await refreshProjects();
      selectProject(p.id);
      setName("");
      notify(`Project "${p.name}" created`, "success");
    } catch (e) {
      handleError(e);
    }
  };
  const loadSamples = async () => {
    if (!project) return;
    try {
      const r = await api.post<{ materials: number; scenarios: number }>(`/projects/${project.id}/load-samples`);
      await refreshProjects();
      notify(`Loaded ${r.materials} illustrative materials and ${r.scenarios} scenarios`, "success");
    } catch (e) {
      handleError(e);
    }
  };
  const exportProject = async () => {
    if (!project) return;
    try {
      downloadJson(`${project.name.replace(/\W+/g, "_")}.apb.json`, await api.get(`/projects/${project.id}/export`));
    } catch (e) {
      handleError(e);
    }
  };
  const importProject = async (file: File) => {
    try {
      const p = await api.post<ProjectDTO>("/projects/import", await file.text());
      await refreshProjects();
      selectProject(p.id);
      notify(`Imported project "${p.name}"`, "success");
    } catch (e) {
      handleError(e);
    }
  };

  return (
    <div className="page">
      <h1>{t("nav.dashboard")}</h1>
      <div className="grid-2">
        <Card title="Project">
          {projects.length ? (
            <Field label="Current project">
              <select value={project?.id ?? ""} onChange={(e) => selectProject(e.target.value)}>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </Field>
          ) : <EmptyState title="No projects yet">Create one below.</EmptyState>}
          {project?.description && <p className="muted">{project.description}</p>}
          <div className="row">
            <input placeholder="New project name" value={name} onChange={(e) => setName(e.target.value)}
              aria-label="new project name" />
            <button type="button" onClick={create}>Create project</button>
          </div>
          <div className="row">
            <button type="button" className="secondary" onClick={loadSamples} disabled={!project}>Load sample data</button>
            <button type="button" className="secondary" onClick={exportProject} disabled={!project}>Export project</button>
            <button type="button" className="secondary" onClick={() => fileRef.current?.click()}>Import project…</button>
            <input ref={fileRef} type="file" accept=".json" hidden
              onChange={(e) => e.target.files?.[0] && importProject(e.target.files[0])} />
          </div>
          <p className="notice">{t("disclaimer.sample")}</p>
        </Card>
        <Card title="Overview">
          <div className="stats">
            <Stat label="Materials" value={project?.material_count ?? 0} />
            <Stat label="Scenarios" value={project?.scenario_count ?? 0} />
            <Stat label="Recent calculations" value={recent.length} />
          </div>
          {meta && (
            <p className="muted small">Engine {String(meta.engine_version)} · {meta.properties} properties ·
              {" "}{meta.rules} blending rules · {meta.components} reference components · {meta.specifications}
              {" "}specification sets · {meta.reactions} library reactions</p>
          )}
        </Card>
      </div>
      <Card title="Recent calculations">
        {recent.length ? (
          <table className="data">
            <thead><tr><th>When</th><th>Kind</th><th>Status</th><th className="num">Duration [ms]</th><th>Input hash</th></tr></thead>
            <tbody>{recent.map((r) => (
              <tr key={r.id}><td>{fmtDate(r.created_at)}</td><td>{r.kind}</td>
                <td><StatusBadge tone={r.status === "ok" ? "good" : "critical"} label={r.status} /></td>
                <td className="num">{fmt(r.duration_ms, 3)}</td><td><code>{r.input_hash.slice(0, 12)}</code></td></tr>
            ))}</tbody>
          </table>
        ) : <EmptyState title="No calculations yet">Run a blend, cut analysis or balance to see history here.</EmptyState>}
      </Card>
      <Card title="Workflow">
        <ol className="workflow">
          <li><a href="#/catalog">Pick materials from the catalog</a> — crude oils, refinery streams, products, gases,
            pure compounds, chemicals, catalysts - or create, import and estimate your own.</li>
          <li><a href="#/materials">Add crudes, feedstocks, components or pseudo-components</a> — enter assay data,
            distillation curves and properties with their units, quality and uncertainty.</li>
          <li><a href="#/distillation">Characterise assays and create cuts</a> — yields, cut properties, curve conversions.</li>
          <li><a href="#/blend">Blend</a> and <a href="#/optimize">optimise</a> against product specifications.</li>
          <li><a href="#/reactions">Model reactions</a> (stoichiometry, equilibrium, kinetics, hydrotreating).</li>
          <li><a href="#/refinery">Close the refinery mass balance</a> and reconcile plant data.</li>
          <li><a href="#/history">Audit and reproduce</a> any calculation.</li>
        </ol>
      </Card>
    </div>
  );
}
