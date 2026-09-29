import { useState } from "react";
import { api } from "../api/client";
import type { BlendResultDTO, CalcEnvelope, Issue } from "../api/types";
import { BarChart } from "../components/charts";
import { PropertyResultsTable } from "../components/results";
import { Card, Collapsible, EmptyState, Field, IssueList, Spinner, StatusBadge } from "../components/ui";
import { t } from "../i18n";
import { fmt } from "../lib/format";
import { unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";
import { useMaterials } from "../state/useProject";

interface OptRow { material_id: string; cost: number; min_amount: number; max_amount: number | null }
interface Constraint { property_id: string; min: number | null; max: number | null; unit: string; temperature_c: number | null }
interface ConstraintReport {
  property_id: string; kind: string; limit: string; verified_value: number | null; satisfied: boolean | null;
  binding: boolean; shadow_price: number | null; relaxation_needed: number | null; note: string;
}
interface OptResult {
  status: string; amounts: Record<string, number>; fractions: Record<string, number>; cost: number | null;
  constraints: ConstraintReport[]; verification: BlendResultDTO | null; issues: Issue[]; message: string;
}

export default function Optimize() {
  const { project, specs, properties, propertyById, handleError, reportIssues } = useApp();
  const { materials } = useMaterials();
  const [rows, setRows] = useState<OptRow[]>([]);
  const [cons, setCons] = useState<Constraint[]>([]);
  const [specId, setSpecId] = useState("");
  const [basis, setBasis] = useState<"volume" | "mass" | "mole">("volume");
  const [total, setTotal] = useState(1);
  const [res, setRes] = useState<CalcEnvelope<OptResult> | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async () => {
    if (!project) return;
    setBusy(true);
    try {
      const r = await api.post<CalcEnvelope<OptResult>>("/calc/optimize", {
        project_id: project.id, basis, total_amount: total, spec_id: specId || null,
        components: rows.filter((x) => x.material_id).map((x) => ({ ...x, max_amount: x.max_amount })),
        constraints: cons.filter((c) => c.property_id).map((c) => ({ property_id: c.property_id, min: c.min, max: c.max,
          unit: c.unit, temperature_c: c.temperature_c })),
      });
      setRes(r);
      reportIssues("Optimiser", r.result.issues);
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  if (!project) return <div className="page"><EmptyState title={t("common.noProject")} /></div>;
  const o = res?.result;
  const unitOf = { volume: "m³", mass: "kg", mole: "kmol" }[basis];
  return (
    <div className="page">
      <h1>{t("nav.optimize")}</h1>
      <p className="muted">Minimum-cost blend subject to specifications. Constraints of index-type properties are imposed
        exactly in a linear programme (HiGHS); the optimum is then verified with the full blending engine, and
        non-linear properties are checked afterwards.</p>
      <Card title="Problem" actions={<button type="button" onClick={run} disabled={busy}>{busy ? <Spinner /> : t("common.run")}</button>}>
        <div className="form-grid">
          <Field label="Decision basis"><select value={basis} onChange={(e) => setBasis(e.target.value as typeof basis)}>
            <option value="volume">volume</option><option value="mass">mass</option><option value="mole">mole</option></select></Field>
          <Field label={`Total amount [${unitOf}] (1 = fractions)`}><input type="number" min={0} step="any" value={total}
            onChange={(e) => setTotal(parseFloat(e.target.value))} /></Field>
          <Field label="Specification set"><select value={specId} onChange={(e) => setSpecId(e.target.value)}>
            <option value="">none (custom constraints only)</option>
            {specs.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
        </div>
        <h3>Components</h3>
        <table className="data edit">
          <thead><tr><th>Material</th><th>Cost per {unitOf}</th><th>Min [{unitOf}]</th><th>Max [{unitOf}]</th><th /></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={i}>
              <td><select value={r.material_id} aria-label="material" onChange={(e) =>
                setRows(rows.map((x, k) => (k === i ? { ...x, material_id: e.target.value } : x)))}>
                <option value="">select…</option>{materials.map((m) => <option key={m.key} value={m.key}>{m.name}</option>)}</select></td>
              <td><input type="number" step="any" value={r.cost} aria-label="cost" onChange={(e) =>
                setRows(rows.map((x, k) => (k === i ? { ...x, cost: parseFloat(e.target.value) } : x)))} /></td>
              <td><input type="number" step="any" min={0} value={r.min_amount} aria-label="minimum" onChange={(e) =>
                setRows(rows.map((x, k) => (k === i ? { ...x, min_amount: parseFloat(e.target.value) || 0 } : x)))} /></td>
              <td><input type="number" step="any" min={0} value={r.max_amount ?? ""} aria-label="maximum" onChange={(e) =>
                setRows(rows.map((x, k) => (k === i ? { ...x, max_amount: e.target.value === "" ? null
                  : parseFloat(e.target.value) } : x)))} /></td>
              <td><button type="button" className="link" aria-label="remove" onClick={() =>
                setRows(rows.filter((_, k) => k !== i))}>✕</button></td>
            </tr>
          ))}</tbody>
        </table>
        <button type="button" className="secondary" onClick={() =>
          setRows([...rows, { material_id: "", cost: 0, min_amount: 0, max_amount: null }])}>Add component</button>
        <h3>Custom constraints</h3>
        <table className="data edit">
          <thead><tr><th>Property</th><th>Min</th><th>Max</th><th>Unit</th><th>@ T [°C]</th><th /></tr></thead>
          <tbody>{cons.map((c, i) => {
            const def = propertyById[c.property_id];
            const upd = (p: Partial<Constraint>) => setCons(cons.map((x, k) => (k === i ? { ...x, ...p } : x)));
            return (
              <tr key={i}>
                <td><select value={c.property_id} aria-label="constraint property" onChange={(e) => {
                  const d = propertyById[e.target.value];
                  upd({ property_id: e.target.value, unit: d ? d.display_unit || d.canonical_unit : "" });
                }}><option value="">select…</option>
                  {properties.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></td>
                <td><input type="number" step="any" value={c.min ?? ""} aria-label="min" onChange={(e) =>
                  upd({ min: e.target.value === "" ? null : parseFloat(e.target.value) })} /></td>
                <td><input type="number" step="any" value={c.max ?? ""} aria-label="max" onChange={(e) =>
                  upd({ max: e.target.value === "" ? null : parseFloat(e.target.value) })} /></td>
                <td><select value={c.unit} aria-label="unit" onChange={(e) => upd({ unit: e.target.value })}>
                  {(def?.units ?? [c.unit]).map((u) => <option key={u} value={u}>{unitLabel(u) || "–"}</option>)}</select></td>
                <td>{def?.temperature_dependent ? <input type="number" value={c.temperature_c ?? ""} aria-label="temperature"
                  onChange={(e) => upd({ temperature_c: e.target.value === "" ? null : parseFloat(e.target.value) })} /> : "—"}</td>
                <td><button type="button" className="link" aria-label="remove" onClick={() =>
                  setCons(cons.filter((_, k) => k !== i))}>✕</button></td>
              </tr>
            );
          })}</tbody>
        </table>
        <button type="button" className="secondary" onClick={() =>
          setCons([...cons, { property_id: "", min: null, max: null, unit: "", temperature_c: null }])}>Add constraint</button>
      </Card>
      {o && (
        <Card title="Result">
          <p><StatusBadge tone={o.status === "optimal" ? "good" : "critical"} label={o.status} /> {o.message}
            {o.cost !== null && <> · objective (cost) = <strong>{fmt(o.cost, 6)}</strong></>}</p>
          {o.status === "optimal" && (
            <BarChart title={`Optimal amounts [${unitOf}]`} unit={unitOf}
              categories={Object.keys(o.amounts)} series={[{ id: "a", label: "amount", values: Object.values(o.amounts) }]} />
          )}
          <h3>Constraints</h3>
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Property</th><th>Limit (canonical units)</th><th>How enforced</th><th className="num">Verified value</th>
                <th>Satisfied</th><th>Binding</th><th className="num">Shadow price</th><th className="num">Relaxation needed</th><th>Note</th></tr></thead>
              <tbody>{o.constraints.map((c, i) => (
                <tr key={i}><td>{propertyById[c.property_id]?.name ?? c.property_id}</td><td>{c.limit}</td>
                  <td>{c.kind === "lp" ? "exact (LP)" : "checked afterwards"}</td><td className="num">{fmt(c.verified_value)}</td>
                  <td>{c.satisfied === null ? "—" : <StatusBadge tone={c.satisfied ? "good" : "critical"}
                    label={c.satisfied ? "yes" : "no"} />}</td>
                  <td>{c.binding ? "binding" : ""}</td><td className="num">{fmt(c.shadow_price, 4)}</td>
                  <td className="num">{fmt(c.relaxation_needed, 4)}</td><td className="small">{c.note}</td></tr>
              ))}</tbody>
            </table>
          </div>
          {o.verification && (
            <Collapsible title="Verification: full blend of the optimum">
              <PropertyResultsTable results={o.verification.properties} />
            </Collapsible>
          )}
          <IssueList issues={o.issues} />
        </Card>
      )}
    </div>
  );
}
