import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CalcEnvelope, ComponentSummary, Issue } from "../api/types";
import { Card, EmptyState, Field, IssueList, Spinner, StatusBadge } from "../components/ui";
import { t } from "../i18n";
import { fmt } from "../lib/format";
import { useApp } from "../state/AppContext";

interface FlashOut {
  phase: string; beta: number; x: number[]; y: number[]; k: number[]; z_liquid: number | null; z_vapor: number | null;
  iterations: number; components: string[]; model: string; issues: Issue[];
}
interface EosOut { z_roots: number[]; z_stable: number; phi: number[]; density_kg_m3: number; enthalpy_departure_J_mol: number;
  components: string[]; notes: string[] }

export default function Thermo() {
  const { handleError } = useApp();
  const [db, setDb] = useState<ComponentSummary[]>([]);
  const [rows, setRows] = useState<{ id: string; z: number }[]>([{ id: "CH4", z: 0.5 }, { id: "C3H8", z: 0.3 },
    { id: "nC6H14", z: 0.2 }]);
  const [T, setT] = useState(25);
  const [P, setP] = useState(2000);
  const [model, setModel] = useState<"PR" | "SRK">("PR");
  const [flash, setFlash] = useState<FlashOut | null>(null);
  const [eos, setEos] = useState<EosOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [psatComp, setPsatComp] = useState("C3H8");
  const [psatT, setPsatT] = useState(25);
  const [psat, setPsat] = useState<number | null>(null);
  useEffect(() => { api.get<ComponentSummary[]>("/components").then(setDb).catch(handleError); }, [handleError]);
  const eosCapable = db.filter((c) => c.tc !== null && c.pc !== null && c.omega !== null);

  const run = async () => {
    setBusy(true);
    const body = { components: rows.map((r) => r.id), composition: rows.map((r) => r.z), temperature: T,
      temperature_unit: "degC", pressure: P, pressure_unit: "kPa", model };
    try {
      const [f, e] = await Promise.all([api.post<CalcEnvelope<FlashOut>>("/calc/thermo/flash", body),
        api.post<CalcEnvelope<EosOut>>("/calc/thermo/eos", body)]);
      setFlash(f.result);
      setEos(e.result);
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  const runPsat = async () => {
    try {
      const r = await api.post<CalcEnvelope<{ psat_Pa: number }>>("/calc/thermo/psat", { component: psatComp,
        temperature: psatT, temperature_unit: "degC", model });
      setPsat(r.result.psat_Pa);
    } catch (e) {
      handleError(e);
    }
  };
  return (
    <div className="page">
      <h1>{t("nav.thermo")}</h1>
      <p className="muted">Cubic equations of state (Peng–Robinson, SRK) with Michelsen stability analysis and PT flash.
        Benchmarked against CoolProp reference equations: hydrocarbon vapour pressures within ~1–3 %, dense-gas Z within
        ~3 % (PR) / ~2 % (SRK). Polar and associating systems (water, alcohols, amines) need CPA or activity models.</p>
      <div className="grid-2">
        <Card title="Mixture state" actions={<button type="button" onClick={run} disabled={busy}>{busy ? <Spinner /> : "Flash"}</button>}>
          <table className="data edit"><thead><tr><th>Component</th><th>Mole fraction</th><th /></tr></thead>
            <tbody>{rows.map((r, i) => (
              <tr key={i}><td><select value={r.id} aria-label="component" onChange={(e) =>
                setRows(rows.map((x, k) => (k === i ? { ...x, id: e.target.value } : x)))}>
                {eosCapable.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.formula})</option>)}</select></td>
                <td><input type="number" step="any" min={0} value={r.z} aria-label="mole fraction" onChange={(e) =>
                  setRows(rows.map((x, k) => (k === i ? { ...x, z: parseFloat(e.target.value) } : x)))} /></td>
                <td><button type="button" className="link" aria-label="remove" onClick={() =>
                  setRows(rows.filter((_, k) => k !== i))}>✕</button></td></tr>))}</tbody></table>
          <button type="button" className="secondary" onClick={() => setRows([...rows, { id: "N2", z: 0 }])}>Add component</button>
          <div className="form-grid">
            <Field label="T [°C]"><input type="number" value={T} onChange={(e) => setT(parseFloat(e.target.value))} /></Field>
            <Field label="P [kPa]"><input type="number" value={P} onChange={(e) => setP(parseFloat(e.target.value))} /></Field>
            <Field label="Model"><select value={model} onChange={(e) => setModel(e.target.value as "PR" | "SRK")}>
              <option value="PR">Peng–Robinson</option><option value="SRK">Soave–Redlich–Kwong</option></select></Field>
          </div>
        </Card>
        <Card title="Flash result">
          {flash ? (
            <>
              <p><StatusBadge tone="neutral" label={flash.phase} /> vapour fraction β = <strong>{fmt(flash.beta, 5)}</strong>
                {" "}({flash.model}, {flash.iterations} iterations)</p>
              <table className="data compact"><thead><tr><th>Component</th><th className="num">x (liquid)</th>
                <th className="num">y (vapour)</th><th className="num">K</th></tr></thead>
                <tbody>{flash.components.map((c, i) => (
                  <tr key={c}><td>{c}</td><td className="num">{fmt(flash.x[i], 5)}</td><td className="num">{fmt(flash.y[i], 5)}</td>
                    <td className="num">{fmt(flash.k[i], 5)}</td></tr>))}</tbody></table>
              {eos && <p className="small">Feed EOS: Z roots {eos.z_roots.map((z) => fmt(z, 5)).join(", ")}; stable Z = {fmt(eos.z_stable, 5)};
                ρ = {fmt(eos.density_kg_m3, 5)} kg/m³; H − H<sup>ig</sup> = {fmt(eos.enthalpy_departure_J_mol, 5)} J/mol.
                <span className="muted"> {eos.notes.join(" ")}</span></p>}
              <IssueList issues={flash.issues} />
            </>
          ) : <EmptyState title="No flash yet" />}
        </Card>
      </div>
      <Card title="Pure-component vapour pressure">
        <div className="row">
          <select value={psatComp} onChange={(e) => setPsatComp(e.target.value)} aria-label="component">
            {eosCapable.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
          <input type="number" value={psatT} onChange={(e) => setPsatT(parseFloat(e.target.value))} aria-label="temperature °C" />
          <span>°C</span><button type="button" onClick={runPsat}>Calculate</button>
          {psat !== null && <strong>P<sub>sat</sub> = {fmt(psat / 1000, 5)} kPa ({model})</strong>}
        </div>
      </Card>
    </div>
  );
}
