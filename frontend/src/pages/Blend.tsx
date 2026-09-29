import { Library } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { catalogApi, type PreflightResult } from "../api/catalog";
import { api } from "../api/client";
import type { BlendCalcResult, BlendComponentIn, CalcEnvelope, PropertyResult, ScenarioDTO } from "../api/types";
import { CatalogPicker } from "../components/CatalogPicker";
import { LineChart } from "../components/charts";
import { PreflightPanel } from "../components/preflight";
import { curveSeries } from "../lib/curves";
import { PropertyDetail, PropertyResultsTable, SpecReportTable, propertyLabel } from "../components/results";
import { Card, Collapsible, EmptyState, Field, IssueList, SpecBadge, Spinner, StatusBadge, Tabs } from "../components/ui";
import { t } from "../i18n";
import { downloadCsv, downloadJson } from "../lib/export";
import { fmt, fmtPct } from "../lib/format";
import { toDisplay, unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";
import { useSelection, type SelectedEntry } from "../state/selection";
import { useMaterials, useScenarios } from "../state/useProject";

export const AMOUNT_UNITS = ["vol%", "wt%", "mol%", "kg", "t", "m3", "bbl", "kmol", "kg/h", "t/h", "m3/h", "bbl/d",
  "kbbl/d", "kmol/h", "Nm3/h"];

interface Recipe {
  id: string;
  name: string;
  components: BlendComponentIn[];
}

interface Options {
  uncertainty: "linear" | "monte_carlo" | "none";
  missing_data: "range" | "skip";
  apply_shrinkage: boolean;
  normalize: boolean;
  d86_method: "daubert_1994" | "riazi_daubert_1986";
  rule_overrides: Record<string, string>;
}

const DEFAULT_OPTIONS: Options = { uncertainty: "linear", missing_data: "range", apply_shrinkage: false,
  normalize: false, d86_method: "daubert_1994", rule_overrides: {} };

type TabId = "properties" | "spec" | "curves" | "fractions" | "compare" | "issues";

/** Catalog entries -> recipe lines. Mixed gas/condensed selections default to wt% (vol% is not a common basis). */
export function linesFromSelection(items: SelectedEntry[], existing: BlendComponentIn[]): BlendComponentIn[] {
  const known = new Set(existing.map((c) => c.catalog_id).filter(Boolean));
  const fresh = items.filter((x) => !known.has(x.id));
  const all = [...existing, ...fresh.map((x) => ({ catalog_id: x.id, amount: 0, unit: "wt%" }))];
  const share = all.length ? Math.round((100 / all.length) * 1e4) / 1e4 : 0;
  const allZero = existing.every((c) => !c.amount);
  if (!allZero) return all;
  // equal split in wt%; the last line takes the rounding remainder so the recipe sums to exactly 100 %
  const last = Math.round((100 - share * (all.length - 1)) * 1e4) / 1e4;
  return all.map((c, i) => ({ ...c, amount: i === all.length - 1 ? last : share, unit: c.unit.endsWith("%") ? "wt%" : c.unit }));
}

export default function Blend() {
  const { project, specs, properties, reportIssues, handleError, notify } = useApp();
  const { materials } = useMaterials();
  const { scenarios, reload: reloadScenarios } = useScenarios("blend");
  const [scenarioId, setScenarioId] = useState<string>("");
  const [recipe, setRecipe] = useState<Recipe>({ id: "my_blend", name: "My blend", components: [] });
  const [specId, setSpecId] = useState<string>("");
  const [options, setOptions] = useState<Options>(DEFAULT_OPTIONS);
  const [result, setResult] = useState<CalcEnvelope<BlendCalcResult> | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<TabId>("properties");
  const [preflight, setPreflight] = useState<PreflightResult | null>(null);
  const [ackKey, setAckKey] = useState<string>("");
  const [pendingSave, setPendingSave] = useState(false);
  const [names, setNames] = useState<Record<string, string>>({});
  const selection = useSelection();
  const [params, setParams] = useSearchParams();

  const addFromSelection = () => {
    setNames((n) => ({ ...n, ...Object.fromEntries(selection.items.map((x) => [x.id, x.name])) }));
    setRecipe((r) => ({ ...r, components: linesFromSelection(selection.items, r.components) }));
  };
  useEffect(() => {
    if (params.get("from") === "selection" && selection.items.length) {
      setScenarioId("");
      setRecipe({ id: "catalog_blend", name: "Catalog blend", components: [] });
      addFromSelection();
      setResult(null);
      params.delete("from");
      setParams(params, { replace: true });
    }
  }, [params]);

  const loadScenario = (s: ScenarioDTO | undefined) => {
    if (!s) return;
    const inp = s.input as { recipe: Recipe; spec_id?: string; options?: Partial<Options> };
    setRecipe(inp.recipe);
    setSpecId(inp.spec_id ?? "");
    setOptions({ ...DEFAULT_OPTIONS, ...(inp.options ?? {}) });
    setResult(null);
  };
  useEffect(() => {
    if (!scenarioId && scenarios.length && !recipe.components.length) {
      setScenarioId(scenarios[0].id);
      loadScenario(scenarios[0]);
    }
  }, [scenarios, scenarioId]);

  const total = recipe.components.reduce((s, c) => s + (Number.isFinite(c.amount) ? c.amount : 0), 0);
  const isFraction = recipe.components.every((c) => c.unit.endsWith("%"));

  const recipeKey = JSON.stringify([recipe.components, options.normalize]);
  const run = async (save = false, acknowledged = false) => {
    if (!project) return;
    setBusy(true);
    try {
      if (!acknowledged && ackKey !== recipeKey) {
        const pf = await catalogApi.preflight(recipe.components, project.id, options.normalize);
        if (!pf.ok || pf.requires_acknowledgement) {
          setPreflight(pf);
          setPendingSave(save);
          return;
        }
      }
      setPreflight(null);
      const body = { project_id: project.id, recipe, spec_id: specId || null, options, save_as_material: save };
      const r = await api.post<CalcEnvelope<BlendCalcResult>>("/calc/blend", body);
      setResult(r);
      setSelected(null);
      const b = r.result.blend;
      reportIssues(`Blend: ${recipe.name}`, [...b.issues, ...b.properties.flatMap((p) =>
        p.issues.filter((i) => i.severity !== "info").map((i) => ({ ...i, message: `${propertyLabel(p)}: ${i.message}` })))]);
      if (save && r.saved_material) notify(`Blend saved as material "${r.saved_material.key}" (v${r.saved_material.version})`, "success");
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  const saveScenario = async () => {
    if (!project) return;
    const input = { recipe, spec_id: specId || null, options };
    try {
      const existing = scenarios.find((s) => s.id === scenarioId && s.name === recipe.name);
      const s = existing
        ? await api.put<ScenarioDTO>(`/projects/${project.id}/scenarios/${existing.id}`, { name: recipe.name, kind: "blend", input })
        : await api.post<ScenarioDTO>(`/projects/${project.id}/scenarios`, { name: recipe.name, kind: "blend", input });
      await reloadScenarios();
      setScenarioId(s.id);
      notify("Scenario saved", "success");
    } catch (e) {
      handleError(e);
    }
  };
  const exportXlsx = async () => {
    if (!result) return;
    const b = result.result.blend;
    const props = b.properties.map((p) => ({ property: propertyLabel(p), value: p.value, low: p.low, high: p.high,
      unit: p.unit, expanded_uncertainty: p.uncertainty?.expanded ?? null, status: p.status, confidence: p.confidence,
      quality: p.quality, method: p.rule_name, reference: p.reference,
      warnings: p.issues.filter((i) => i.severity !== "info").map((i) => i.message).join(" | ") }));
    const sheets: Record<string, { columns: string[]; rows: Record<string, unknown>[] }> = {
      properties: { columns: Object.keys(props[0] ?? { property: "" }), rows: props },
      recipe: { columns: ["material", "amount", "unit", "mass_fraction", "volume_fraction"],
        rows: b.fractions.material_ids.map((m, i) => ({ material: m, amount: recipe.components[i]?.amount,
          unit: recipe.components[i]?.unit, mass_fraction: b.fractions.mass?.[i], volume_fraction: b.fractions.volume?.[i] })) },
      provenance: { columns: ["calculation_id", "input_hash", "engine_version"], rows: [{
        calculation_id: result.calculation_id, input_hash: result.input_hash, engine_version: result.engine_version }] },
    };
    if (result.result.spec_report) {
      sheets.specification = { columns: ["property_id", "min", "max", "value", "status", "message"],
        rows: result.result.spec_report.checks as unknown as Record<string, unknown>[] };
    }
    try {
      await api.download("/export", { format: "xlsx", filename: recipe.id, sheets }, `${recipe.id}.xlsx`);
    } catch (e) {
      handleError(e);
    }
  };

  const proceed = () => {
    setAckKey(recipeKey);
    void run(pendingSave, true);
  };
  const label = (c: BlendComponentIn) => names[c.catalog_id ?? ""] ?? c.catalog_id;

  if (!project) return <div className="page"><EmptyState title={t("common.noProject")} /></div>;
  const b = result?.result.blend;
  const sel = b?.properties.find((p) => p.key === selected) ?? null;
  const altProps = properties.filter((p) => p.alternative_rules.length > 0);

  return (
    <div className="page">
      <h1>{t("nav.blend")}</h1>
      <Card title="Recipe" actions={
        <>
          <button type="button" onClick={() => run(false)} disabled={busy || !recipe.components.length}>
            {busy ? <Spinner /> : t("common.run")}</button>
          <button type="button" className="secondary" onClick={saveScenario}>Save scenario</button>
          <button type="button" className="secondary" onClick={() => run(true)} disabled={busy}>Run & save as material</button>
        </>}>
        <div className="form-grid">
          <Field label="Scenario"><select value={scenarioId} onChange={(e) => { setScenarioId(e.target.value);
            loadScenario(scenarios.find((s) => s.id === e.target.value)); }}>
            <option value="">— new —</option>{scenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></Field>
          <Field label="Blend name"><input value={recipe.name} onChange={(e) => setRecipe({ ...recipe, name: e.target.value })} /></Field>
          <Field label="Blend id"><input value={recipe.id} onChange={(e) =>
            setRecipe({ ...recipe, id: e.target.value.replace(/[^A-Za-z0-9_.:-]/g, "_") })} /></Field>
          <Field label="Specification"><select value={specId} onChange={(e) => setSpecId(e.target.value)}>
            <option value="">none</option>{specs.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></Field>
        </div>
        <table className="data edit">
          <thead><tr><th>Component</th><th>Amount</th><th>Unit</th><th /></tr></thead>
          <tbody>
            {recipe.components.map((c, i) => (
              <tr key={i}>
                <td>{c.catalog_id ? (
                  <span title={`catalog entry ${c.catalog_id}`}><Library size={13} aria-hidden="true" /> {label(c)}{" "}
                    <span className="tag">catalog</span></span>
                ) : (
                  <select value={c.material_id ?? ""} aria-label="component material"
                    onChange={(e) => setRecipe({ ...recipe, components: recipe.components.map((x, k) =>
                      k === i ? { ...x, material_id: e.target.value } : x) })}>
                    <option value="">select project material…</option>
                    {materials.map((m) => <option key={m.key} value={m.key}>{m.name}</option>)}
                  </select>)}</td>
                <td><input type="number" step="any" min={0} value={Number.isFinite(c.amount) ? c.amount : ""} aria-label="amount"
                  onChange={(e) => setRecipe({ ...recipe, components: recipe.components.map((x, k) =>
                    k === i ? { ...x, amount: parseFloat(e.target.value) } : x) })} /></td>
                <td><select value={c.unit} aria-label="amount unit" onChange={(e) => setRecipe({ ...recipe,
                  components: recipe.components.map((x, k) => (k === i ? { ...x, unit: e.target.value } : x)) })}>
                  {AMOUNT_UNITS.map((u) => <option key={u} value={u}>{unitLabel(u)}</option>)}</select></td>
                <td><button type="button" className="link" aria-label="remove component" onClick={() =>
                  setRecipe({ ...recipe, components: recipe.components.filter((_, k) => k !== i) })}>✕</button></td>
              </tr>
            ))}
          </tbody>
          <tfoot><tr><td><button type="button" className="secondary" onClick={() => setRecipe({ ...recipe,
            components: [...recipe.components, { material_id: "", amount: 0, unit: recipe.components[0]?.unit ?? "vol%" }] })}>
            Add project material</button></td>
            <td className={isFraction && Math.abs(total - 100) > 0.5 ? "num warn" : "num"}>Σ = {fmt(total, 6)}</td><td /><td /></tr>
          </tfoot>
        </table>
        <div className="row wrap catalog-add">
          <CatalogPicker label="add a catalog material to the recipe" placeholder="Add any material from the catalog…"
            exclude={recipe.components.map((c) => c.catalog_id ?? "")}
            onPick={(e) => { setNames((n) => ({ ...n, [e.id]: e.name })); setRecipe({ ...recipe, components: [...recipe.components,
              { catalog_id: e.id, amount: 0, unit: recipe.components[0]?.unit ?? (e.phase === "gas" ? "wt%" : "vol%") }] }); }} />
          {selection.items.length > 0 && <button type="button" className="secondary" onClick={addFromSelection}>
            Add catalog selection ({selection.items.length})</button>}
        </div>
        {preflight && <PreflightPanel result={preflight} onProceed={proceed} onCancel={() => setPreflight(null)} />}
        {isFraction && Math.abs(total - 100) > 0.5 && !options.normalize && (
          <p className="notice">Fractions sum to {fmt(total, 6)} %, not 100 %. Correct them or enable “normalise”.</p>
        )}
        <Collapsible title="Calculation options">
          <div className="form-grid">
            <Field label="Uncertainty propagation"><select value={options.uncertainty} onChange={(e) =>
              setOptions({ ...options, uncertainty: e.target.value as Options["uncertainty"] })}>
              <option value="linear">linear (GUM)</option><option value="monte_carlo">Monte Carlo</option>
              <option value="none">none</option></select></Field>
            <Field label="Missing component data"><select value={options.missing_data} onChange={(e) =>
              setOptions({ ...options, missing_data: e.target.value as Options["missing_data"] })}>
              <option value="range">report a range</option><option value="skip">do not calculate</option></select></Field>
            <Field label="D86 ↔ TBP method"><select value={options.d86_method} onChange={(e) =>
              setOptions({ ...options, d86_method: e.target.value as Options["d86_method"] })}>
              <option value="daubert_1994">Daubert (1994) / API TDB</option>
              <option value="riazi_daubert_1986">Riazi–Daubert (1986)</option></select></Field>
            <label className="check"><input type="checkbox" checked={options.apply_shrinkage}
              onChange={(e) => setOptions({ ...options, apply_shrinkage: e.target.checked })} />
              API MPMS 12.3 shrinkage (binary crude/light blends)</label>
            <label className="check"><input type="checkbox" checked={options.normalize}
              onChange={(e) => setOptions({ ...options, normalize: e.target.checked })} /> normalise fractions to 100 %</label>
          </div>
          <h4>Blending-rule overrides</h4>
          <div className="form-grid">
            {altProps.map((p) => (
              <Field key={p.id} label={p.name}><select value={options.rule_overrides[p.id] ?? ""} onChange={(e) => {
                const ro = { ...options.rule_overrides };
                if (e.target.value) ro[p.id] = e.target.value; else delete ro[p.id];
                setOptions({ ...options, rule_overrides: ro });
              }}>
                <option value="">default: {p.default_rule}</option>
                {p.alternative_rules.map((r) => <option key={r} value={r}>{r}</option>)}
              </select></Field>
            ))}
          </div>
        </Collapsible>
      </Card>

      {b && result && (
        <Card title={`${t("blend.results")} — ${b.name}`} actions={
          <>
            <button type="button" className="secondary" onClick={() => downloadCsv(`${recipe.id}.csv`,
              ["property", "value", "low", "high", "unit", "u_expanded", "status", "confidence", "quality", "method"],
              b.properties.map((p) => ({ property: propertyLabel(p), value: p.value, low: p.low, high: p.high, unit: p.unit,
                u_expanded: p.uncertainty?.expanded ?? null, status: p.status, confidence: p.confidence,
                quality: p.quality, method: p.rule_name })))}>CSV</button>
            <button type="button" className="secondary" onClick={exportXlsx}>XLSX</button>
            <button type="button" className="secondary" onClick={() => downloadJson(`${recipe.id}.json`, result)}>JSON</button>
            <button type="button" className="secondary" onClick={() => window.print()}>PDF (print)</button>
          </>}>
          <p className="muted small">Calculation <code>{result.calculation_id}</code> · input hash <code>
            {result.input_hash.slice(0, 16)}</code> · engine {result.engine_version} · {fmt(result.duration_ms, 3)} ms.
            {" "}{t("legend.quality")}</p>
          {result.result.spec_report && (
            <p>Specification: <SpecBadge value={result.result.spec_report.status} />{" "}
              <span className="muted">{result.result.spec_report.spec_name}</span></p>
          )}
          <Tabs<TabId> value={tab} onChange={setTab} tabs={[
            { id: "properties", label: `Properties (${b.properties.length})` },
            { id: "spec", label: "Specification" }, { id: "curves", label: "Distillation" },
            { id: "fractions", label: "Composition" }, { id: "compare", label: "Compare scenarios" },
            { id: "issues", label: `Issues (${b.issues.length})` }]} />
          {tab === "properties" && (
            <div className="split wide-left">
              <PropertyResultsTable results={b.properties} selected={selected} onSelect={setSelected} />
              <div>{sel ? <PropertyDetail result={sel} /> : <EmptyState title="Select a property">to see its method,
                equation, assumptions, uncertainty basis and input trace.</EmptyState>}</div>
            </div>
          )}
          {tab === "spec" && (result.result.spec_report ? <SpecReportTable report={result.result.spec_report} />
            : <EmptyState title="No specification selected" />)}
          {tab === "curves" && (b.tbp || b.d86 ? (
            <LineChart title="Blended distillation" xLabel={`% distilled (${(b.tbp ?? b.d86)!.basis})`} yLabel="Temperature [°C]"
              series={[...(b.tbp ? curveSeries(b.tbp, "tbp", "TBP (blended)", 0) : []),
                ...(b.d86 ? curveSeries(b.d86, "d86", "ASTM D86 (converted)", 1) : [])]} />
          ) : <EmptyState title="No blended distillation curve">All components need a distillation curve.</EmptyState>)}
          {tab === "fractions" && <Fractions result={result.result} />}
          {tab === "compare" && <Compare scenarios={scenarios} />}
          {tab === "issues" && <IssueList issues={b.issues} />}
        </Card>
      )}
    </div>
  );
}

function Fractions({ result }: { result: BlendCalcResult }) {
  const f = result.blend.fractions;
  const c = result.blend.compatibility;
  return (
    <div>
      <table className="data">
        <thead><tr><th>Component</th><th className="num">Mass</th><th className="num">Volume</th><th className="num">Mole</th></tr></thead>
        <tbody>{f.names.map((n, i) => (
          <tr key={n}><td>{n}</td><td className="num">{fmtPct(f.mass ? f.mass[i] * 100 : null, 3)}</td>
            <td className="num">{fmtPct(f.volume ? f.volume[i] * 100 : null, 3)}</td>
            <td className="num">{fmtPct(f.mole ? f.mole[i] * 100 : null, 3)}</td></tr>
        ))}</tbody>
      </table>
      {f.total_mass !== null && <p className="small">Totals: mass {fmt(f.total_mass)} kg{f.amount_class === "flow" ? "/s" : ""},
        volume {fmt(f.total_volume)} m³ (15 °C, ideal), {fmt(f.total_moles)} mol</p>}
      {f.assumptions.length > 0 && <ul className="small">{f.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>}
      {c && (
        <div className="notice">
          <strong>{c.model}: </strong>
          <StatusBadge tone={c.compatible === null ? "neutral" : c.compatible ? "good" : "critical"}
            label={c.compatible === null ? "not evaluated" : c.compatible ? "compatible" : "incompatible"} /> {c.message}
        </div>
      )}
    </div>
  );
}

function Compare({ scenarios }: { scenarios: ScenarioDTO[] }) {
  const { project, handleError, units, prefs, propertyById } = useApp();
  const [picked, setPicked] = useState<string[]>([]);
  const [rows, setRows] = useState<{ name: string; props: PropertyResult[]; spec?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (!project) return;
    setBusy(true);
    try {
      const out = [];
      for (const id of picked) {
        const s = scenarios.find((x) => x.id === id)!;
        const r = await api.post<CalcEnvelope<BlendCalcResult>>("/calc/blend", { project_id: project.id,
          ...(s.input as Record<string, unknown>) });
        out.push({ name: s.name, props: r.result.blend.properties, spec: r.result.spec_report?.status });
      }
      setRows(out);
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  const keys = useMemo(() => Array.from(new Set(rows.flatMap((r) => r.props.filter((p) => p.value !== null)
    .map((p) => p.key)))), [rows]);
  return (
    <div>
      <div className="row wrap">
        {scenarios.map((s) => (
          <label key={s.id} className="check"><input type="checkbox" checked={picked.includes(s.id)} onChange={(e) =>
            setPicked(e.target.checked ? [...picked, s.id] : picked.filter((x) => x !== s.id))} />{s.name}</label>
        ))}
        <button type="button" onClick={run} disabled={busy || picked.length < 1}>{busy ? <Spinner /> : "Compare"}</button>
      </div>
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Property</th>{rows.map((r) => <th key={r.name} className="num">{r.name}
              {r.spec && <div><SpecBadge value={r.spec as "pass"} /></div>}</th>)}</tr></thead>
            <tbody>{keys.map((k) => {
              const any = rows.flatMap((r) => r.props).find((p) => p.key === k)!;
              return (
                <tr key={k}><td>{propertyLabel(any)}</td>{rows.map((r) => {
                  const p = r.props.find((x) => x.key === k);
                  const d = p ? toDisplay(units, prefs.units, propertyById[p.property_id], p.value, p.unit) : null;
                  return <td key={r.name} className="num">{d ? `${fmt(d.value)} ${unitLabel(d.unit)}` : "—"}</td>;
                })}</tr>
              );
            })}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
