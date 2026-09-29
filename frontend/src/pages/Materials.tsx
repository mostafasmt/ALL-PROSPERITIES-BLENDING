import { useEffect, useMemo, useRef, useState } from "react";
import { catalogApi } from "../api/catalog";
import { api } from "../api/client";
import { CatalogPicker } from "../components/CatalogPicker";
import type { CurveEntry, MaterialDoc, MaterialSummary, PropertyEntry, Quality } from "../api/types";
import { LineChart } from "../components/charts";
import { Card, Collapsible, EmptyState, Field, IssueList, QualityTag, StatusBadge } from "../components/ui";
import { t } from "../i18n";
import { fmt, fmtDate } from "../lib/format";
import { unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";
import { fetchMaterial, useMaterials } from "../state/useProject";

export const CATEGORIES = ["pure_component", "pseudo_component", "mixture", "crude_oil", "condensate", "refinery_stream",
  "intermediate", "product_cut", "blendstock", "product", "blend", "gas", "additive", "chemical", "catalyst", "water",
  "solid", "utility"];
export const PHASES = ["liquid", "gas", "solid", "multiphase", "unknown"];
export const ROLES = ["unspecified", "feed", "product", "intermediate", "recycle", "blend_component", "stored", "fuel",
  "flare", "loss", "utility", "effluent"];
const QUALITIES: Quality[] = ["measured", "reference", "calculated", "correlated", "simulated", "estimated", "assumed"];
const CURVE_TYPES = ["TBP", "D2892", "D5236", "D5177", "D86", "D1160", "D2887", "D7169"];

function blankMaterial(): MaterialDoc {
  return { id: "new_material", name: "New material", category: "blendstock", phase: "liquid", stream_role: "unspecified",
    properties: [], distillation: [], property_curves: [] };
}

export default function Materials() {
  const { project, handleError, notify } = useApp();
  const { materials, reload } = useMaterials();
  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState<MaterialDoc | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [versions, setVersions] = useState<{ version: number; note: string; actor: string; created_at: string }[]>([]);
  const [importIssues, setImportIssues] = useState<Parameters<typeof IssueList>[0]["issues"]>([]);
  const fileRef = useRef<HTMLInputElement>(null);

  const open = async (key: string) => {
    if (!project) return;
    try {
      setCurrent(await fetchMaterial(project.id, key));
      setIsNew(false);
      setVersions(await api.get(`/projects/${project.id}/materials/${encodeURIComponent(key)}/versions`));
    } catch (e) {
      handleError(e);
    }
  };
  const save = async () => {
    if (!project || !current) return;
    try {
      if (isNew) await api.post(`/projects/${project.id}/materials`, current as unknown as Record<string, unknown>);
      else await api.put(`/projects/${project.id}/materials/${encodeURIComponent(current.id)}`,
        current as unknown as Record<string, unknown>);
      notify(`Saved ${current.name}`, "success");
      await reload();
      await open(current.id);
    } catch (e) {
      handleError(e);
    }
  };
  const remove = async () => {
    if (!project || !current || isNew) return;
    if (!window.confirm(`Delete material "${current.name}"? Its history remains in the audit log.`)) return;
    try {
      await api.del(`/projects/${project.id}/materials/${encodeURIComponent(current.id)}`);
      setCurrent(null);
      await reload();
    } catch (e) {
      handleError(e);
    }
  };
  const importFile = async (file: File) => {
    if (!project) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await api.post<{ created: number; updated: number; issues: never[] }>(
        `/projects/${project.id}/materials/import`, fd);
      setImportIssues(r.issues);
      notify(`Imported: ${r.created} created, ${r.updated} updated`, "success");
      await reload();
    } catch (e) {
      handleError(e);
    }
  };

  const addFromCatalog = async (id: string, name: string) => {
    if (!project) return;
    try {
      await catalogApi.addToProject(project.id, [id]);
      notify(`Added “${name}” from the catalog`, "success");
      await reload();
      await open(id);
    } catch (e) {
      handleError(e);
    }
  };
  const publish = async () => {
    if (!project || !current || isNew) return;
    const cid = window.prompt("Catalog id for the published material:", current.id);
    if (!cid) return;
    try {
      const e = await catalogApi.publish(project.id, current.id, { catalog_id: cid });
      notify(`Published “${e.name}” to the material catalog`, "success");
    } catch (e) {
      handleError(e);
    }
  };

  const filtered = materials.filter((m) => !query || `${m.key} ${m.name} ${m.category}`.toLowerCase()
    .includes(query.toLowerCase()));

  if (!project) return <div className="page"><EmptyState title={t("common.noProject")} /></div>;
  return (
    <div className="page">
      <h1>{t("nav.materials")}</h1>
      <div className="split">
        <Card title={`Materials (${materials.length})`} actions={
          <>
            <button type="button" onClick={() => { setCurrent(blankMaterial()); setIsNew(true); setVersions([]); }}>New</button>
            <button type="button" className="secondary" onClick={() => fileRef.current?.click()}>Import…</button>
            <input ref={fileRef} type="file" accept=".csv,.xlsx,.json" hidden
              onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} />
          </>}>
          <CatalogPicker label="copy a catalog material into the project" placeholder="Add from the material catalog…"
            exclude={materials.map((m) => m.key)} onPick={(e) => addFromCatalog(e.id, e.name)} />
          <input type="search" placeholder="Search project materials…" value={query} onChange={(e) => setQuery(e.target.value)}
            aria-label="search materials" />
          <ul className="list">
            {filtered.map((m) => (
              <MaterialListItem key={m.key} m={m} active={current?.id === m.key} onOpen={() => open(m.key)} />
            ))}
          </ul>
          {importIssues.length > 0 && <Collapsible title={`Import messages (${importIssues.length})`}>
            <IssueList issues={importIssues} /></Collapsible>}
          <p className="muted small">Import CSV/XLSX in long format (material_id, property, value, unit, …) or wide format
            (columns such as <code>density [kg/m3]</code>, <code>kinematic_viscosity@40C [cSt]</code>). An XLSX sheet named
            <code> distillation</code> adds curves.</p>
        </Card>
        {current ? (
          <MaterialEditor doc={current} onChange={setCurrent} onSave={save} onDelete={remove} isNew={isNew}
            versions={versions} onPublish={publish} />
        ) : <Card><EmptyState title="Select a material">or create a new one.</EmptyState></Card>}
      </div>
    </div>
  );
}

function MaterialListItem({ m, active, onOpen }: { m: MaterialSummary; active: boolean; onOpen: () => void }) {
  return (
    <li>
      <button type="button" className={active ? "list-item active" : "list-item"} onClick={onOpen}>
        <span className="strong">{m.name}</span>
        <span className="muted small">{m.key} · {m.category} · v{m.version}{m.has_distillation ? " · curve" : ""}</span>
      </button>
    </li>
  );
}

function MaterialEditor({ doc, onChange, onSave, onDelete, isNew, versions, onPublish }: {
  doc: MaterialDoc; onChange: (d: MaterialDoc) => void; onSave: () => void; onDelete: () => void; isNew: boolean;
  versions: { version: number; note: string; actor: string; created_at: string }[]; onPublish: () => void;
}) {
  const set = <K extends keyof MaterialDoc>(k: K, v: MaterialDoc[K]) => onChange({ ...doc, [k]: v });
  return (
    <Card title={isNew ? "New material" : doc.name} actions={
      <>
        <button type="button" onClick={onSave}>{t("common.save")}</button>
        {!isNew && <button type="button" className="secondary" onClick={onPublish}
          title="make this material reusable in every project">Publish to catalog</button>}
        {!isNew && <button type="button" className="danger" onClick={onDelete}>{t("common.delete")}</button>}
      </>}>
      <div className="form-grid">
        <Field label="ID (unique key)"><input value={doc.id} disabled={!isNew}
          onChange={(e) => set("id", e.target.value.replace(/[^A-Za-z0-9_.:-]/g, "_"))} /></Field>
        <Field label="Name"><input value={doc.name} onChange={(e) => set("name", e.target.value)} /></Field>
        <Field label="Category"><select value={doc.category} onChange={(e) => set("category", e.target.value)}>
          {CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Phase"><select value={doc.phase} onChange={(e) => set("phase", e.target.value)}>
          {PHASES.map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Refinery role"><select value={doc.stream_role} onChange={(e) => set("stream_role", e.target.value)}>
          {ROLES.map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Component DB id (optional)"><input value={doc.component_id ?? ""}
          onChange={(e) => set("component_id", e.target.value || null)} /></Field>
      </div>
      <Field label="Description"><textarea rows={2} value={doc.description ?? ""}
        onChange={(e) => set("description", e.target.value)} /></Field>
      <h3>Properties</h3>
      <PropertiesEditor rows={doc.properties} onChange={(p) => set("properties", p)} />
      <h3>Distillation curves</h3>
      <CurvesEditor curves={doc.distillation} onChange={(c) => set("distillation", c)} />
      {doc.property_curves.length > 0 && (
        <>
          <h3>Property distribution curves (assay)</h3>
          <ul>{doc.property_curves.map((pc, k) => (
            <li key={k}>{pc.property} [{pc.unit}] vs mid-{pc.basis}% — {pc.points.length} points
              <span className="muted small"> ({pc.points.map((p) => `${p[0]}:${fmt(p[1], 3)}`).join(", ")})</span></li>
          ))}</ul>
        </>
      )}
      {versions.length > 0 && (
        <Collapsible title={`Version history (${versions.length})`}>
          <table className="data compact"><thead><tr><th>Version</th><th>When</th><th>Who</th><th>Note</th></tr></thead>
            <tbody>{versions.map((v) => <tr key={v.version}><td>v{v.version}</td><td>{fmtDate(v.created_at)}</td>
              <td>{v.actor}</td><td>{v.note}</td></tr>)}</tbody></table>
        </Collapsible>
      )}
    </Card>
  );
}

function PropertiesEditor({ rows, onChange }: { rows: PropertyEntry[]; onChange: (r: PropertyEntry[]) => void }) {
  const { properties, propertyById } = useApp();
  const [adding, setAdding] = useState("");
  const options = useMemo(() => [...properties].sort((a, b) => a.name.localeCompare(b.name)), [properties]);
  const update = (i: number, patch: Partial<PropertyEntry>) =>
    onChange(rows.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const add = () => {
    const def = propertyById[adding];
    if (!def) return;
    onChange([...rows, { property: def.id, value: 0, unit: def.display_unit || def.canonical_unit, quality: "measured",
      temperature: def.temperature_dependent && def.reference_temperature ? def.reference_temperature - 273.15 : null,
      temperature_unit: "degC" }]);
    setAdding("");
  };
  return (
    <div>
      <div className="table-wrap">
        <table className="data edit">
          <thead><tr><th>Property</th><th>Value</th><th>Unit</th><th>@ T [°C]</th><th>Quality</th><th>± u (1σ)</th>
            <th>Source / method</th><th /></tr></thead>
          <tbody>
            {rows.map((r, i) => {
              const def = propertyById[r.property];
              return (
                <tr key={i}>
                  <td title={def?.blend_notes.join("\n")}>{def?.name ?? r.property}
                    {def?.safety_critical && <StatusBadge tone="serious" label="safety" />}</td>
                  <td><input type="number" step="any" value={Number.isFinite(r.value) ? r.value : ""}
                    onChange={(e) => update(i, { value: parseFloat(e.target.value) })} aria-label="value" /></td>
                  <td><select value={r.unit ?? ""} onChange={(e) => update(i, { unit: e.target.value })} aria-label="unit">
                    {Array.from(new Set([r.unit ?? "", ...(def?.units ?? [])])).filter(Boolean)
                      .map((u) => <option key={u} value={u}>{unitLabel(u) || "–"}</option>)}
                  </select></td>
                  <td>{def?.temperature_dependent ? <input type="number" step="any" value={r.temperature ?? ""}
                    onChange={(e) => update(i, { temperature: e.target.value === "" ? null : parseFloat(e.target.value),
                      temperature_unit: "degC" })} aria-label="temperature" /> : <span className="muted">—</span>}</td>
                  <td><select value={r.quality ?? "measured"} onChange={(e) => update(i, { quality: e.target.value as Quality })}
                    aria-label="quality">{QUALITIES.map((q) => <option key={q}>{q}</option>)}</select>
                    {" "}<QualityTag value={r.quality ?? "measured"} /></td>
                  <td><input type="number" step="any" min={0} value={r.uncertainty ?? ""}
                    onChange={(e) => update(i, { uncertainty: e.target.value === "" ? null : parseFloat(e.target.value),
                      uncertainty_unit: r.unit })} aria-label="uncertainty" /></td>
                  <td><input value={r.source?.reference ?? r.method ?? ""} placeholder="e.g. LIMS id, ASTM D4052"
                    onChange={(e) => update(i, { source: { ...(r.source ?? {}), kind: r.source?.kind ?? "user",
                      reference: e.target.value } })} aria-label="source" /></td>
                  <td><button type="button" className="link" onClick={() => onChange(rows.filter((_, k) => k !== i))}
                    aria-label="remove property">✕</button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="row">
        <select value={adding} onChange={(e) => setAdding(e.target.value)} aria-label="property to add">
          <option value="">Add property…</option>
          {options.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.group})</option>)}
        </select>
        <button type="button" className="secondary" onClick={add} disabled={!adding}>{t("common.add")}</button>
      </div>
    </div>
  );
}

function CurvesEditor({ curves, onChange }: { curves: CurveEntry[]; onChange: (c: CurveEntry[]) => void }) {
  const [text, setText] = useState<Record<number, string>>({});
  useEffect(() => setText({}), [curves.length]);
  const update = (i: number, patch: Partial<CurveEntry>) => onChange(curves.map((c, k) => (k === i ? { ...c, ...patch } : c)));
  const parse = (s: string): [number, number][] => s.split(/\n+/).map((l) => l.split(/[,;\s]+/).filter(Boolean)
    .map(Number)).filter((p) => p.length >= 2 && p.every(Number.isFinite)).map((p) => [p[0], p[1]] as [number, number]);
  return (
    <div>
      {curves.map((c, i) => (
        <div key={i} className="curve-editor">
          <div className="form-grid">
            <Field label="Test method"><select value={c.type} onChange={(e) => update(i, { type: e.target.value })}>
              {CURVE_TYPES.map((x) => <option key={x}>{x}</option>)}</select></Field>
            <Field label="Basis"><select value={c.basis ?? ""} onChange={(e) =>
              update(i, { basis: (e.target.value || null) as CurveEntry["basis"] })}>
              <option value="">default</option><option value="volume">volume</option><option value="mass">mass</option>
            </select></Field>
            <Field label="Temperature unit"><select value={c.unit ?? "degC"} onChange={(e) => update(i, { unit: e.target.value })}>
              {["degC", "degF", "K"].map((u) => <option key={u} value={u}>{unitLabel(u)}</option>)}</select></Field>
            {c.type === "D1160" && <Field label="Pressure [mmHg] (blank = AET)"><input type="number" value={c.pressure ?? ""}
              onChange={(e) => update(i, { pressure: e.target.value ? parseFloat(e.target.value) : null,
                pressure_unit: "mmHg" })} /></Field>}
          </div>
          <div className="grid-2">
            <Field label="Points: percent, temperature (one per line)">
              <textarea rows={8} value={text[i] ?? c.points.map((p) => `${p[0]}, ${p[1]}`).join("\n")}
                onChange={(e) => setText({ ...text, [i]: e.target.value })}
                onBlur={(e) => update(i, { points: parse(e.target.value) })} />
            </Field>
            <LineChart title={`${c.type} curve`} xLabel="% distilled" yLabel={`T [${unitLabel(c.unit ?? "degC")}]`}
              series={[{ id: "c", label: c.type, points: c.points }]} height={220} />
          </div>
          <button type="button" className="link" onClick={() => onChange(curves.filter((_, k) => k !== i))}>Remove curve</button>
        </div>
      ))}
      <button type="button" className="secondary" onClick={() => onChange([...curves, { type: "D86", unit: "degC",
        points: [[0, 150], [50, 200], [100, 250]], quality: "measured" }])}>Add curve</button>
    </div>
  );
}
