import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CalcEnvelope, CurveDTO, Issue, MaterialDoc, PropertyResult } from "../api/types";
import { BarChart, LineChart, type LineSeries } from "../components/charts";
import { propertyLabel } from "../components/results";
import { Card, ConfidenceBadge, EmptyState, Field, IssueList, Spinner, Tabs } from "../components/ui";
import { t } from "../i18n";
import { downloadCsv } from "../lib/export";
import { fmt } from "../lib/format";
import { toDisplay, unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";
import { useMaterials } from "../state/useProject";

const TYPES = ["D86", "TBP", "D2892", "D5236", "D1160", "D2887", "D7169"];

export default function Distillation() {
  const [tab, setTab] = useState<"curves" | "cuts">("cuts");
  return (
    <div className="page">
      <h1>{t("nav.distillation")}</h1>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "cuts", label: "Assay cuts & yields" },
        { id: "curves", label: "Curve tools (convert / interpolate)" }]} />
      {tab === "curves" ? <CurveTools /> : <Cuts />}
    </div>
  );
}

interface InterpResult {
  curve: CurveDTO;
  points: { percent: number; temperature_c: number; extrapolated: boolean; confidence: "high" | "medium" | "low" }[];
  issues: Issue[];
  riazi_fit: { t0_K: number; A: number; B: number; rms_K: number } | null;
}

function CurveTools() {
  const { handleError, reportIssues } = useApp();
  const [type, setType] = useState("D86");
  const [text, setText] = useState("0, 165.6\n10, 176.7\n30, 193.3\n50, 206.7\n70, 222.8\n90, 242.8\n100, 260");
  const [pressure, setPressure] = useState<string>("10");
  const [method, setMethod] = useState("daubert_1994");
  const [reconcile, setReconcile] = useState(false);
  const [smooth, setSmooth] = useState(false);
  const [interp, setInterp] = useState<InterpResult | null>(null);
  const [converted, setConverted] = useState<CurveDTO[]>([]);
  const [busy, setBusy] = useState(false);
  const points = text.split(/\n+/).map((l) => l.split(/[,;\s]+/).filter(Boolean).map(Number))
    .filter((p) => p.length >= 2 && p.every(Number.isFinite)).map((p) => [p[0], p[1]] as [number, number]);
  const curve = { type, points, unit: "degC", ...(type === "D1160" && pressure ? { pressure: parseFloat(pressure),
    pressure_unit: "mmHg" } : {}) };

  const run = async () => {
    setBusy(true);
    try {
      const i = await api.post<CalcEnvelope<InterpResult>>("/calc/distillation/interpolate", {
        curve, reconcile, smooth, percents: [0, 1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 99, 100] });
      setInterp(i.result);
      const targets = type === "D86" ? ["TBP"] : ["TBP", "D86"];
      const outs: CurveDTO[] = [];
      const issues: Issue[] = [...i.result.issues];
      for (const target of targets) {
        try {
          const c = await api.post<CalcEnvelope<{ curve: CurveDTO; issues: Issue[] }>>("/calc/distillation/convert",
            { curve: reconcile ? { ...curve, points: i.result.curve.points } : curve, target, method });
          outs.push(c.result.curve);
          issues.push(...c.result.issues);
        } catch (e) {
          handleError(e);
        }
      }
      setConverted(outs);
      reportIssues("Distillation curve", issues);
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid-2">
      <Card title="Curve" actions={<button type="button" onClick={run} disabled={busy}>{busy ? <Spinner /> : t("common.run")}</button>}>
        <div className="form-grid">
          <Field label="Test method"><select value={type} onChange={(e) => setType(e.target.value)}>
            {TYPES.map((x) => <option key={x}>{x}</option>)}</select></Field>
          {type === "D1160" && <Field label="Pressure [mmHg]"><input value={pressure} onChange={(e) => setPressure(e.target.value)} /></Field>}
          <Field label="D86 ↔ TBP method"><select value={method} onChange={(e) => setMethod(e.target.value)}>
            <option value="daubert_1994">Daubert (1994)</option><option value="riazi_daubert_1986">Riazi–Daubert (1986)</option>
          </select></Field>
        </div>
        <Field label="% distilled, temperature [°C] (one pair per line)">
          <textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <label className="check"><input type="checkbox" checked={reconcile} onChange={(e) => setReconcile(e.target.checked)} />
          reconcile non-monotonic data (isotonic regression)</label>
        <label className="check"><input type="checkbox" checked={smooth} onChange={(e) => setSmooth(e.target.checked)} />
          smooth with Riazi distribution</label>
      </Card>
      <Card title="Result">
        {interp ? (
          <>
            <LineChart title="Distillation curves" xLabel="% distilled" yLabel="Temperature [°C]"
              series={[{ id: "in", label: `${type} (input)`, points: interp.curve.points },
                ...converted.map((c, k) => ({ id: c.curve_type + k, label: `${c.curve_type} (converted)`, points: c.points,
                  dashed: true }))]} />
            {interp.riazi_fit && <p className="small muted">Riazi distribution fit: T0 = {fmt(interp.riazi_fit.t0_K - 273.15, 4)} °C,
              A = {fmt(interp.riazi_fit.A, 4)}, B = {fmt(interp.riazi_fit.B, 4)}, RMS = {fmt(interp.riazi_fit.rms_K, 3)} K</p>}
            <table className="data compact">
              <thead><tr><th className="num">%</th><th className="num">T [°C]</th><th>Source</th><th>Confidence</th></tr></thead>
              <tbody>{interp.points.map((p) => (
                <tr key={p.percent}><td className="num">{p.percent}</td><td className="num">{fmt(p.temperature_c, 5)}</td>
                  <td>{p.extrapolated ? "extrapolated (Riazi tail)" : "interpolated (PCHIP)"}</td>
                  <td><ConfidenceBadge value={p.confidence} /></td></tr>
              ))}</tbody>
            </table>
            {converted.map((c) => <p key={c.curve_type} className="small muted">{c.curve_type}: {c.notes.join("; ")}</p>)}
            <IssueList issues={interp.issues} />
          </>
        ) : <EmptyState title="Enter a curve and run">Interpolation, extrapolation and TBP/D86 conversion appear here.</EmptyState>}
      </Card>
    </div>
  );
}

interface CutResultDTO {
  name: string; t_start: number; t_end: number; yield_vol: number; yield_mass: number; yield_vol_std: number | null;
  cum_vol: number; cum_mass: number; properties: PropertyResult[]; pseudo_component: Record<string, number>;
  issues: Issue[]; open_start?: boolean; open_end?: boolean;
}
/** Measured TBP solid; the Riazi-extrapolated tails dashed in the same colour (same curve, weaker evidence). */
function tbpSeries(res: CutsResult): LineSeries[] {
  const done = res.tbp_completed;
  if (!done) return [{ id: "tbp", label: "TBP", points: res.tbp.points }];
  const [lo, hi] = done.measured_range;
  const pick = (f: (p: number) => boolean) =>
    done.points.filter((p) => f(p.percent)).map((p) => [p.percent, p.temperature] as [number, number]);
  const out: LineSeries[] = [{ id: "tbp", label: "TBP (measured range)", points: pick((p) => p >= lo && p <= hi) }];
  const tail = pick((p) => p >= hi);
  const head = pick((p) => p <= lo);
  if (tail.length > 1) out.push({ id: "tail", label: "extrapolated (Riazi)", points: tail, dashed: true, colorIndex: 0 });
  if (head.length > 1) out.push({ id: "head", label: "extrapolated (IBP side)", points: head, dashed: true, colorIndex: 0 });
  return out;
}

/** Cut markers sit at the cumulative yield on the TBP curve's own basis (vol% or wt%). */
function cumOnTbpBasis(res: CutsResult, c: CutResultDTO): number {
  return res.tbp.basis === "mass" ? c.cum_mass : c.cum_vol;
}

/** "IBP–65 °C", "65–180 °C", "550+ °C": open-ended cuts are labelled as such, not with an extrapolated end point. */
function cutRange(c: CutResultDTO): string {
  const s = fmt(c.t_start - 273.15, 3);
  const e = fmt(c.t_end - 273.15, 3);
  if (c.open_start && c.open_end) return "whole material";
  if (c.open_end) return `${s}+ °C`;
  if (c.open_start) return `IBP–${e} °C`;
  return `${s}–${e} °C`;
}

interface CompletedTbp {
  basis: string; unit: string; measured_range: [number, number];
  points: { percent: number; temperature: number; extrapolated: boolean }[];
}
interface CutsResult {
  cuts: CutResultDTO[]; tbp: CurveDTO; tbp_completed?: CompletedTbp; cut_materials: MaterialDoc[]; closure: { property_id: string; whole_measured: number; recombined: number;
    deviation_pct: number | null }[]; issues: Issue[];
  characterization: { basis: string; kw_constant: number | null; sg_whole: number; vabp: number; meabp: number; mw: number; slices: number };
}

function Cuts() {
  const { project, handleError, reportIssues, units, prefs, propertyById, notify } = useApp();
  const { materials } = useMaterials();
  const withCurve = materials.filter((m) => m.has_distillation);
  const [mid, setMid] = useState("");
  const [preset, setPreset] = useState("full_range");
  const [presets, setPresets] = useState<Record<string, { name: string; start_c: number | null; end_c: number | null }[]>>({});
  const [custom, setCustom] = useState<{ name: string; start_c: number | null; end_c: number | null }[]>([]);
  const [res, setRes] = useState<CutsResult | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get<typeof presets>("/cut-presets").then((p) => { setPresets(p); setCustom(p.full_range ?? []); }).catch(handleError);
  }, [handleError]);
  useEffect(() => {
    if (!mid && withCurve.length) setMid((withCurve.find((m) => m.category === "crude_oil") ?? withCurve[0]).key);
  }, [withCurve, mid]);

  const run = async () => {
    if (!project || !mid) return;
    setBusy(true);
    try {
      const body = preset === "custom" ? { project_id: project.id, material_id: mid, cuts: custom }
        : { project_id: project.id, material_id: mid, preset };
      const r = await api.post<CalcEnvelope<CutsResult>>("/calc/distillation/cuts", body);
      setRes(r.result);
      reportIssues("Assay cuts", [...r.result.issues, ...r.result.cuts.flatMap((c) => c.issues)]);
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  const saveCuts = async (docs: MaterialDoc[]) => {
    if (!project) return;
    try {
      for (const d of docs.filter((x) => x.properties.length)) {
        const exists = materials.some((m) => m.key === d.id);
        if (exists) await api.put(`/projects/${project.id}/materials/${encodeURIComponent(d.id)}`, d as never);
        else await api.post(`/projects/${project.id}/materials`, d as never);
      }
      notify(`Saved ${docs.length} cut materials; they can now be blended`, "success");
    } catch (e) {
      handleError(e);
    }
  };
  if (!project) return <EmptyState title={t("common.noProject")} />;
  const propKeys = res ? Array.from(new Set(res.cuts.flatMap((c) => c.properties.filter((p) => p.value !== null)
    .map((p) => p.key)))) : [];
  const cell = (c: CutResultDTO, key: string) => {
    const p = c.properties.find((x) => x.key === key);
    if (!p || p.value === null) return "—";
    const d = toDisplay(units, prefs.units, propertyById[p.property_id], p.value, p.unit);
    return fmt(d.value, 4);
  };
  const unitFor = (key: string) => {
    const p = res!.cuts.flatMap((c) => c.properties).find((x) => x.key === key)!;
    return unitLabel(toDisplay(units, prefs.units, propertyById[p.property_id], p.value, p.unit).unit);
  };
  return (
    <>
      <Card title="Assay" actions={<button type="button" onClick={run} disabled={busy || !mid}>{busy ? <Spinner /> : t("common.run")}</button>}>
        <div className="form-grid">
          <Field label="Material with a distillation curve"><select value={mid} onChange={(e) => setMid(e.target.value)}>
            {withCurve.map((m) => <option key={m.key} value={m.key}>{m.name}</option>)}</select></Field>
          <Field label="Cut scheme"><select value={preset} onChange={(e) => setPreset(e.target.value)}>
            {Object.keys(presets).map((p) => <option key={p} value={p}>{p}</option>)}<option value="custom">custom</option>
          </select></Field>
        </div>
        {preset === "custom" && (
          <table className="data edit">
            <thead><tr><th>Cut</th><th>Start [°C TBP] (blank = IBP)</th><th>End [°C TBP] (blank = FBP)</th><th /></tr></thead>
            <tbody>{custom.map((c, i) => {
              const upd = (p: Partial<typeof c>) => setCustom(custom.map((x, k) => (k === i ? { ...x, ...p } : x)));
              return (
                <tr key={i}><td><input value={c.name} aria-label="cut name" onChange={(e) => upd({ name: e.target.value })} /></td>
                  <td><input type="number" value={c.start_c ?? ""} aria-label="start" onChange={(e) =>
                    upd({ start_c: e.target.value === "" ? null : parseFloat(e.target.value) })} /></td>
                  <td><input type="number" value={c.end_c ?? ""} aria-label="end" onChange={(e) =>
                    upd({ end_c: e.target.value === "" ? null : parseFloat(e.target.value) })} /></td>
                  <td><button type="button" className="link" aria-label="remove" onClick={() =>
                    setCustom(custom.filter((_, k) => k !== i))}>✕</button></td></tr>
              );
            })}</tbody>
          </table>
        )}
        {preset === "custom" && <button type="button" className="secondary" onClick={() =>
          setCustom([...custom, { name: "New cut", start_c: null, end_c: null }])}>Add cut</button>}
        <p className="muted small">Cut points are TBP (atmospheric-equivalent) temperatures. Cuts are ideal sharp separations;
          properties are obtained by blending characterised slices with the same rules as any blend.</p>
      </Card>
      {res && (
        <>
          <div className="grid-2">
            <BarChart title="Cut yields" unit="%" categories={res.cuts.map((c) => c.name)}
              series={[{ id: "v", label: "vol%", values: res.cuts.map((c) => c.yield_vol) },
                { id: "w", label: "wt%", values: res.cuts.map((c) => c.yield_mass) }]} />
            <LineChart title="TBP curve with cut points" xLabel={`% distilled (${res.tbp.basis})`} yLabel="TBP [°C]"
              series={tbpSeries(res)}
              markers={res.cuts.slice(0, -1).filter((c) => c.yield_vol > 0).map((c) => ({ x: cumOnTbpBasis(res, c),
                label: `${fmt(c.t_end - 273.15, 3)} °C` }))} />
          </div>
          <Card title="Cut yields and properties" actions={
            <button type="button" className="secondary" onClick={() => downloadCsv("cuts.csv", ["cut", "yield_vol", "yield_mass",
              ...propKeys], res.cuts.map((c) => ({ cut: c.name, yield_vol: c.yield_vol, yield_mass: c.yield_mass,
              ...Object.fromEntries(propKeys.map((k) => [k, c.properties.find((p) => p.key === k)?.value ?? null])) })))}>
              CSV</button>}>
            <p className="small muted">Characterisation: {res.characterization.slices} slices, basis {res.characterization.basis},
              {res.characterization.kw_constant !== null ? ` constant Watson K = ${fmt(res.characterization.kw_constant, 4)},` : ""}
              {" "}MeABP {fmt(res.characterization.meabp - 273.15, 4)} °C, MW {fmt(res.characterization.mw, 4)} g/mol.</p>
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Property</th>{res.cuts.map((c) => <th key={c.name} className="num">{c.name}
                  <div className="muted small">{cutRange(c)}</div></th>)}<th>Unit</th></tr></thead>
                <tbody>
                  <tr><td>Yield (vol%) ± u</td>{res.cuts.map((c) => <td key={c.name} className="num strong">{fmt(c.yield_vol, 4)}
                    {c.yield_vol_std !== null && <span className="muted"> ± {fmt(c.yield_vol_std, 2)}</span>}</td>)}<td>vol%</td></tr>
                  <tr><td>Yield (wt%)</td>{res.cuts.map((c) => <td key={c.name} className="num">{fmt(c.yield_mass, 4)}</td>)}<td>wt%</td></tr>
                  <tr><td>Cumulative (vol%)</td>{res.cuts.map((c) => <td key={c.name} className="num">{fmt(c.cum_vol, 4)}</td>)}<td>vol%</td></tr>
                  {propKeys.map((k) => {
                    const any = res.cuts.flatMap((c) => c.properties).find((p) => p.key === k)!;
                    return <tr key={k}><td title={`${any.rule_name}; ${any.quality}`}>{propertyLabel(any)}
                      {any.quality === "correlated" && <span className="tag tag-correlated">corr.</span>}</td>
                      {res.cuts.map((c) => <td key={c.name} className="num">{cell(c, k)}</td>)}<td>{unitFor(k)}</td></tr>;
                  })}
                </tbody>
              </table>
            </div>
            {res.closure.length > 0 && (
              <>
                <h4>Assay closure (distribution curves recombined vs whole-material data)</h4>
                <table className="data compact"><thead><tr><th>Property</th><th className="num">Whole</th><th className="num">Recombined</th>
                  <th className="num">Deviation</th></tr></thead>
                  <tbody>{res.closure.map((c) => <tr key={c.property_id}><td>{c.property_id}</td><td className="num">{fmt(c.whole_measured)}</td>
                    <td className="num">{fmt(c.recombined)}</td><td className="num">{fmt(c.deviation_pct, 3)} %</td></tr>)}</tbody></table>
              </>
            )}
            <IssueList issues={[...res.issues, ...res.cuts.flatMap((c) => c.issues)]} />
            <button type="button" className="secondary" onClick={() => saveCuts(res.cut_materials)}>
              Save cuts to material library (for blending)</button>
          </Card>
        </>
      )}
    </>
  );
}
