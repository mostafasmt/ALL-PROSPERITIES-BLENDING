import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CalcEnvelope, Issue, LibraryReaction } from "../api/types";
import { Card, EmptyState, Field, IssueList, Spinner, StatusBadge, Tabs } from "../components/ui";
import { t } from "../i18n";
import { fmt } from "../lib/format";
import { useApp } from "../state/AppContext";

interface ReactionDTO {
  equation: string; balanced: boolean; residuals: Record<string, number>; mass_residual: number;
  species: Record<string, { formula: string; mw: number; component_id: string | null; charge: number; phase: string | null }>;
  issues: Issue[];
}
interface ThermoAt { T: number; dh_J_mol: number; dg_J_mol: number; ln_k: number; k: number; extrapolated: boolean }
interface ParseResult {
  reaction: ReactionDTO;
  thermo: { complete: boolean; dh298_J_mol: number | null; dg298_J_mol: number | null; missing: string[]; issues: Issue[] };
  thermo_at: ThermoAt[];
}
interface ReactorOut {
  model: string; inlet: Record<string, number>; outlet: Record<string, number>; extents: number[];
  conversions: Record<string, number>; yields: Record<string, number>; selectivities: Record<string, number>;
  element_balance: Record<string, { in: number; out: number }>; mass_in: number; mass_out: number;
  duty_kw: number | null; issues: Issue[]; extra: { equilibrium?: { equation: string; ln_K: number; ln_Q: number; K: number }[] };
}

export default function Reactions() {
  const { handleError, reportIssues } = useApp();
  const [library, setLibrary] = useState<LibraryReaction[]>([]);
  const [equation, setEquation] = useState("CO + H2O <=> CO2 + H2");
  const [temps, setTemps] = useState("298.15, 500, 700, 900, 1100");
  const [parsed, setParsed] = useState<ParseResult | null>(null);
  const [reac, setReac] = useState("C7H16, O2");
  const [prod, setProd] = useState("CO2, H2O");
  const [balanced, setBalanced] = useState<string | null>(null);
  const [tab, setTab] = useState<"conversion" | "equilibrium" | "hds">("equilibrium");
  useEffect(() => { api.get<LibraryReaction[]>("/reactions/library").then(setLibrary).catch(handleError); }, [handleError]);

  const analyse = async () => {
    try {
      const r = await api.post<CalcEnvelope<ParseResult>>("/calc/reactions/parse", { equation,
        temperatures_k: temps.split(/[,\s]+/).map(Number).filter((x) => x > 0) });
      setParsed(r.result);
      reportIssues("Reaction", [...r.result.reaction.issues, ...r.result.thermo.issues]);
    } catch (e) {
      handleError(e);
    }
  };
  const doBalance = async () => {
    try {
      const r = await api.post<CalcEnvelope<{ reaction: ReactionDTO }>>("/calc/reactions/balance", {
        reactants: reac.split(",").map((s) => s.trim()).filter(Boolean),
        products: prod.split(",").map((s) => s.trim()).filter(Boolean) });
      setBalanced(r.result.reaction.equation);
    } catch (e) {
      handleError(e);
    }
  };
  return (
    <div className="page">
      <h1>{t("nav.reactions")}</h1>
      <div className="grid-2">
        <Card title="Reaction analysis" actions={<button type="button" onClick={analyse}>Analyse</button>}>
          <Field label="Library"><select value="" onChange={(e) => { if (e.target.value) setEquation(e.target.value); }}>
            <option value="">choose a representative reaction…</option>
            {library.map((r) => <option key={r.id} value={r.equation}>{r.category}: {r.name}</option>)}</select></Field>
          <Field label="Equation (terms separated by ' + '; arrows ->, <=>; charges as HS^-)" hint="Species may be formulas
            (C7H16, CH1.8O0.5) or database ids (nC4H10, MDEA)">
            <input value={equation} onChange={(e) => setEquation(e.target.value)} /></Field>
          <Field label="Temperatures [K]"><input value={temps} onChange={(e) => setTemps(e.target.value)} /></Field>
          {parsed && (
            <>
              <p><StatusBadge tone={parsed.reaction.balanced ? "good" : "critical"}
                label={parsed.reaction.balanced ? "atoms & charge balanced" : "NOT balanced"} />{" "}
                <code>{parsed.reaction.equation}</code></p>
              {!parsed.reaction.balanced && <p>Residuals (products − reactants): {Object.entries(parsed.reaction.residuals)
                .filter(([, v]) => Math.abs(v) > 1e-9).map(([k, v]) => `${k}: ${fmt(v)}`).join(", ")}</p>}
              <table className="data compact"><thead><tr><th>Species</th><th>Formula</th><th className="num">MW</th><th>DB id</th></tr></thead>
                <tbody>{Object.entries(parsed.reaction.species).map(([k, s]) => (
                  <tr key={k}><td>{k}</td><td>{s.formula}{s.charge ? ` (${s.charge > 0 ? "+" : ""}${s.charge})` : ""}</td>
                    <td className="num">{fmt(s.mw, 6)}</td><td>{s.component_id ?? "—"}</td></tr>))}</tbody></table>
              {parsed.thermo.complete ? (
                <table className="data compact">
                  <thead><tr><th className="num">T [K]</th><th className="num">ΔH° [kJ/mol]</th><th className="num">ΔG° [kJ/mol]</th>
                    <th className="num">K</th><th>Cp range</th></tr></thead>
                  <tbody>{parsed.thermo_at.map((r) => (
                    <tr key={r.T}><td className="num">{fmt(r.T, 5)}</td><td className="num">{fmt(r.dh_J_mol / 1000, 5)}</td>
                      <td className="num">{fmt(r.dg_J_mol / 1000, 5)}</td><td className="num">{fmt(r.k, 4)}</td>
                      <td>{r.extrapolated ? <StatusBadge tone="warning" label="extrapolated" /> : "within"}</td></tr>))}</tbody>
                </table>
              ) : <p className="notice">No formation data for: {parsed.thermo.missing.join(", ")} — stoichiometry only.</p>}
              <IssueList issues={[...parsed.reaction.issues, ...parsed.thermo.issues]} />
            </>
          )}
        </Card>
        <Card title="Balance a reaction" actions={<button type="button" onClick={doBalance}>Balance</button>}>
          <Field label="Reactants (comma separated)"><input value={reac} onChange={(e) => setReac(e.target.value)} /></Field>
          <Field label="Products (comma separated)"><input value={prod} onChange={(e) => setProd(e.target.value)} /></Field>
          {balanced && <p><code className="equation">{balanced}</code>{" "}
            <button type="button" className="link" onClick={() => setEquation(balanced)}>use above</button></p>}
          <p className="muted small">Smallest integer coefficients conserving every element and charge (exact rational
            arithmetic). Ambiguous systems (more than one independent reaction) are reported rather than guessed.</p>
        </Card>
      </div>
      <Card title="Reactors">
        <Tabs value={tab} onChange={setTab} tabs={[{ id: "equilibrium", label: "Equilibrium" },
          { id: "conversion", label: "Conversion (stoichiometric)" }, { id: "hds", label: "Hydrotreater (lumped HDS)" }]} />
        {tab === "equilibrium" && <EquilibriumForm defaultEq={equation} />}
        {tab === "conversion" && <ConversionForm defaultEq={equation} />}
        {tab === "hds" && <HDSForm />}
      </Card>
    </div>
  );
}

function parseFlows(s: string): Record<string, number> {
  return Object.fromEntries(s.split(/[,\n]+/).map((x) => x.split(/[:=]/).map((y) => y.trim()))
    .filter((p) => p.length === 2 && p[0] && Number.isFinite(Number(p[1]))).map(([k, v]) => [k, Number(v)]));
}

function ReactorResult({ r }: { r: ReactorOut }) {
  const species = Array.from(new Set([...Object.keys(r.inlet), ...Object.keys(r.outlet)]));
  const closed = Object.values(r.element_balance).every((v) => Math.abs(v.in - v.out) <= 1e-9 * Math.max(1, Math.abs(v.in)));
  return (
    <div>
      <p><StatusBadge tone={closed ? "good" : "critical"} label={closed ? "element balance closed" : "element imbalance"} />
        {" "}mass in {fmt(r.mass_in)} kg/h · out {fmt(r.mass_out)} kg/h
        {r.duty_kw !== null && <> · duty <strong>{fmt(r.duty_kw, 5)} kW</strong></>}</p>
      <table className="data compact">
        <thead><tr><th>Species</th><th className="num">In [kmol/h]</th><th className="num">Out [kmol/h]</th>
          <th className="num">Conversion</th><th className="num">Selectivity</th></tr></thead>
        <tbody>{species.map((k) => (
          <tr key={k}><td>{k}</td><td className="num">{fmt(r.inlet[k] ?? 0, 6)}</td><td className="num">{fmt(r.outlet[k] ?? 0, 6)}</td>
            <td className="num">{r.conversions[k] !== undefined ? `${fmt(r.conversions[k] * 100, 4)} %` : ""}</td>
            <td className="num">{r.selectivities[k] !== undefined ? fmt(r.selectivities[k], 4) : ""}</td></tr>))}</tbody>
      </table>
      {r.extra?.equilibrium && (
        <table className="data compact"><thead><tr><th>Reaction</th><th className="num">K</th><th className="num">ln K</th>
          <th className="num">ln Q (outlet)</th></tr></thead>
          <tbody>{r.extra.equilibrium.map((e) => <tr key={e.equation}><td>{e.equation}</td><td className="num">{fmt(e.K, 5)}</td>
            <td className="num">{fmt(e.ln_K, 6)}</td><td className="num">{fmt(e.ln_Q, 6)}</td></tr>)}</tbody></table>
      )}
      <IssueList issues={r.issues} />
    </div>
  );
}

function EquilibriumForm({ defaultEq }: { defaultEq: string }) {
  const { handleError } = useApp();
  const [eqs, setEqs] = useState(defaultEq);
  const [inlet, setInlet] = useState("CO: 1, H2O: 1");
  const [T, setT] = useState(1000);
  const [P, setP] = useState(100);
  const [out, setOut] = useState<ReactorOut | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const r = await api.post<CalcEnvelope<ReactorOut>>("/calc/reactions/equilibrium", { inlet: parseFlows(inlet),
        equations: eqs.split("\n").map((s) => s.trim()).filter(Boolean), temperature_k: T, pressure_kpa: P });
      setOut(r.result);
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid-2">
      <div>
        <Field label="Reactions (one per line)"><textarea rows={3} value={eqs} onChange={(e) => setEqs(e.target.value)} /></Field>
        <Field label="Feed [kmol/h] (species: amount, …)"><input value={inlet} onChange={(e) => setInlet(e.target.value)} /></Field>
        <div className="form-grid">
          <Field label="T [K]"><input type="number" value={T} onChange={(e) => setT(parseFloat(e.target.value))} /></Field>
          <Field label="P [kPa]"><input type="number" value={P} onChange={(e) => setP(parseFloat(e.target.value))} /></Field>
        </div>
        <button type="button" onClick={run} disabled={busy}>{busy ? <Spinner /> : t("common.run")}</button>
        <p className="muted small">Ideal-gas Gibbs minimisation; pure condensed species (S, C, H2O(l)) at unit activity.</p>
      </div>
      <div>{out ? <ReactorResult r={out} /> : <EmptyState title="No result yet" />}</div>
    </div>
  );
}

function ConversionForm({ defaultEq }: { defaultEq: string }) {
  const { handleError } = useApp();
  const [eq, setEq] = useState(defaultEq.replace("<=>", "->"));
  const [inlet, setInlet] = useState("CO: 10, H2O: 12");
  const [key, setKey] = useState("CO");
  const [conv, setConv] = useState(0.9);
  const [tin, setTin] = useState(600);
  const [tout, setTout] = useState(650);
  const [out, setOut] = useState<ReactorOut | null>(null);
  const run = async () => {
    try {
      const r = await api.post<CalcEnvelope<ReactorOut>>("/calc/reactions/conversion", { inlet: parseFlows(inlet),
        reactions: [{ equation: eq, conversion: conv, key_species: key || null }], t_in_k: tin, t_out_k: tout });
      setOut(r.result);
    } catch (e) {
      handleError(e);
    }
  };
  return (
    <div className="grid-2">
      <div>
        <Field label="Reaction"><input value={eq} onChange={(e) => setEq(e.target.value)} /></Field>
        <Field label="Feed [kmol/h]"><input value={inlet} onChange={(e) => setInlet(e.target.value)} /></Field>
        <div className="form-grid">
          <Field label="Key reactant"><input value={key} onChange={(e) => setKey(e.target.value)} /></Field>
          <Field label="Conversion (0–1)"><input type="number" step="0.01" min={0} max={1} value={conv}
            onChange={(e) => setConv(parseFloat(e.target.value))} /></Field>
          <Field label="T in [K]"><input type="number" value={tin} onChange={(e) => setTin(parseFloat(e.target.value))} /></Field>
          <Field label="T out [K]"><input type="number" value={tout} onChange={(e) => setTout(parseFloat(e.target.value))} /></Field>
        </div>
        <button type="button" onClick={run}>{t("common.run")}</button>
      </div>
      <div>{out ? <ReactorResult r={out} /> : <EmptyState title="No result yet" />}</div>
    </div>
  );
}

interface HDSOut {
  product_sulfur_wt: number; product_nitrogen_wt: number; hds_conversion: number; hdn_conversion: number;
  rate_constant: number; product_mass_flow: number; h2s_mass_flow: number; nh3_mass_flow: number;
  h2_consumed_mass_flow: number; h2_consumption_nm3_per_m3: number; h2_consumption_scf_per_bbl: number;
  heat_release_kw: number | null; mass_balance: { in: number; out: number };
  sulfur_balance: { in: number; product: number; h2s: number }; assumptions: string[]; issues: Issue[];
}

function HDSForm() {
  const { handleError } = useApp();
  const [f, setF] = useState({ feed_mass_flow: 100000, feed_sulfur_wt: 1.2, feed_density: 850, lhsv: 1.5,
    temperature_c: 350, k0: 1.8e10, ea_kj_mol: 110, order: 1.5, activity: 1, feed_nitrogen_wt: 0.02, k0_hdn: 1e9,
    ea_hdn_kj_mol: 110, h2_per_s: 2, h2_per_n: 3, heat_kj_per_mol_h2: -40 });
  const [out, setOut] = useState<HDSOut | null>(null);
  const run = async () => {
    try {
      setOut((await api.post<CalcEnvelope<HDSOut>>("/calc/reactions/hds", f)).result);
    } catch (e) {
      handleError(e);
    }
  };
  const labels: Record<string, string> = { feed_mass_flow: "Feed [kg/h]", feed_sulfur_wt: "Feed S [wt%]",
    feed_density: "Feed density [kg/m³]", lhsv: "LHSV [1/h]", temperature_c: "WABT [°C]", k0: "k0", ea_kj_mol: "Ea [kJ/mol]",
    order: "HDS order n", activity: "Catalyst activity (0–1)", feed_nitrogen_wt: "Feed N [wt%]", k0_hdn: "k0 HDN",
    ea_hdn_kj_mol: "Ea HDN [kJ/mol]", h2_per_s: "mol H2 / mol S", h2_per_n: "mol H2 / mol N",
    heat_kj_per_mol_h2: "Heat [kJ/mol H2]" };
  return (
    <div className="grid-2">
      <div>
        <div className="form-grid">
          {Object.entries(f).map(([k, v]) => (
            <Field key={k} label={labels[k] ?? k}><input type="number" step="any" value={v}
              onChange={(e) => setF({ ...f, [k]: parseFloat(e.target.value) })} /></Field>
          ))}
        </div>
        <button type="button" onClick={run}>{t("common.run")}</button>
        <p className="notice small">Kinetic constants are catalyst- and feed-specific: fit them to pilot or plant data.
          Defaults here are illustrative only.</p>
      </div>
      <div>{out ? (
        <div>
          <table className="data compact"><tbody>
            <tr><td>Product sulfur</td><td className="num strong">{fmt(out.product_sulfur_wt * 1e4, 4)} mg/kg</td></tr>
            <tr><td>HDS conversion</td><td className="num">{fmt(out.hds_conversion * 100, 4)} %</td></tr>
            <tr><td>HDN conversion</td><td className="num">{fmt(out.hdn_conversion * 100, 4)} %</td></tr>
            <tr><td>Chemical H2 consumption</td><td className="num">{fmt(out.h2_consumed_mass_flow, 5)} kg/h ·
              {" "}{fmt(out.h2_consumption_nm3_per_m3, 4)} Nm³/m³ · {fmt(out.h2_consumption_scf_per_bbl, 4)} SCF/bbl</td></tr>
            <tr><td>H2S / NH3 produced</td><td className="num">{fmt(out.h2s_mass_flow, 5)} / {fmt(out.nh3_mass_flow, 4)} kg/h</td></tr>
            <tr><td>Liquid product</td><td className="num">{fmt(out.product_mass_flow, 7)} kg/h</td></tr>
            <tr><td>Mass balance in / out</td><td className="num">{fmt(out.mass_balance.in, 8)} / {fmt(out.mass_balance.out, 8)} kg/h</td></tr>
            {out.heat_release_kw !== null && <tr><td>Heat release</td><td className="num">{fmt(out.heat_release_kw, 5)} kW</td></tr>}
          </tbody></table>
          <h4>Assumptions</h4><ul className="small">{out.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
          <IssueList issues={out.issues} />
        </div>) : <EmptyState title="No result yet" />}</div>
    </div>
  );
}
