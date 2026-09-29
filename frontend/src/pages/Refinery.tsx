import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CalcEnvelope, Issue } from "../api/types";
import { FlowDiagram } from "../components/charts";
import { Card, EmptyState, Field, IssueList, Spinner, Stat, StatusBadge, Tabs } from "../components/ui";
import { t } from "../i18n";
import { fmt } from "../lib/format";
import { useApp } from "../state/AppContext";
import { useScenarios } from "../state/useProject";

interface NodeIn { id: string; name: string; type: string; inventory_change?: number | null; inventory_std?: number | null }
interface StreamIn { id: string; name: string; source: string; target: string; role: string; mass_flow: number | null;
  std?: number | null; composition?: Record<string, number> }
interface Network { name: string; nodes: NodeIn[]; streams: StreamIn[] }
interface NodeBal { node_id: string; name: string; inflow: number | null; outflow: number | null; accumulation: number;
  imbalance: number | null; closure_pct: number | null; status: "closed" | "open" | "incomplete" }
interface BalanceOut {
  closure: { overall: Record<string, number | boolean | null>; by_role: Record<string, number>; nodes: NodeBal[];
    elements: Record<string, { in: number; out: number; unaccounted: number; closure_pct: number }>; issues: Issue[] };
  reconciliation?: {
    variables: { id: string; kind: string; measured: boolean; measured_value: number | null; std: number | null;
      reconciled: number | null; adjustment: number | null; normalized_adjustment: number | null; redundant: boolean;
      observable: boolean; suspect: boolean }[];
    global_test: { gamma: number; dof: number; critical: number | null; p_value: number | null; passed: boolean | null };
    closure_after: BalanceOut["closure"]; issues: Issue[]; assumptions: string[];
  };
}

const NODE_TYPES = ["receipt", "dispatch", "unit", "tank", "blender", "mixer", "splitter", "header", "flare", "combustion",
  "loss", "utility"];
const ROLES = ["feed", "product", "intermediate", "recycle", "blend_component", "stored", "fuel", "flare", "loss", "utility",
  "effluent"];

export default function Refinery() {
  const { project, handleError, reportIssues } = useApp();
  const { scenarios } = useScenarios("balance");
  const [net, setNet] = useState<Network | null>(null);
  const [res, setRes] = useState<BalanceOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<"results" | "streams" | "nodes">("results");
  const [tol, setTol] = useState(0.5);
  const [relStd, setRelStd] = useState(1);
  useEffect(() => {
    if (!net && scenarios.length) setNet(scenarios[0].input.network as Network);
  }, [scenarios, net]);

  const run = async () => {
    if (!net) return;
    setBusy(true);
    try {
      const r = await api.post<CalcEnvelope<BalanceOut>>("/calc/balance", { project_id: project?.id ?? null, network: net,
        reconcile: true, tolerance_pct: tol, default_rel_std: relStd / 100 });
      setRes(r.result);
      reportIssues("Refinery balance", [...r.result.closure.issues, ...(r.result.reconciliation?.issues ?? [])]);
      setTab("results");
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  if (!net) return <div className="page"><h1>{t("nav.refinery")}</h1><EmptyState title="No network">
    Load the sample data on the dashboard, or start an empty network.
    <div><button type="button" onClick={() => setNet({ name: "New network", nodes: [], streams: [] })}>New network</button></div>
  </EmptyState></div>;
  const o = res?.closure.overall;
  const nodeStatus = Object.fromEntries((res?.closure.nodes ?? []).map((n) => [n.node_id, n.status]));
  const recFlows = Object.fromEntries((res?.reconciliation?.variables ?? []).filter((v) => v.kind === "stream")
    .map((v) => [v.id, v.reconciled]));
  return (
    <div className="page">
      <h1>{t("nav.refinery")}</h1>
      <Card title={net.name} actions={<button type="button" onClick={run} disabled={busy}>{busy ? <Spinner /> : "Balance & reconcile"}</button>}>
        <div className="form-grid">
          <Field label="Closure tolerance [%]"><input type="number" step="0.1" value={tol} onChange={(e) => setTol(parseFloat(e.target.value))} /></Field>
          <Field label="Default meter uncertainty [% of flow, 1σ]"><input type="number" step="0.1" value={relStd}
            onChange={(e) => setRelStd(parseFloat(e.target.value))} /></Field>
        </div>
        <FlowDiagram nodes={net.nodes.map((n) => ({ ...n, status: nodeStatus[n.id] }))}
          edges={net.streams.map((s) => ({ id: s.id, name: s.name, source: s.source, target: s.target, role: s.role,
            flow: s.mass_flow ?? (recFlows[s.id] ?? null) }))} />
        <Tabs value={tab} onChange={setTab} tabs={[{ id: "results", label: "Balance results" },
          { id: "streams", label: `Streams (${net.streams.length})` }, { id: "nodes", label: `Nodes (${net.nodes.length})` }]} />
        {tab === "streams" && <StreamsEditor net={net} onChange={setNet} />}
        {tab === "nodes" && <NodesEditor net={net} onChange={setNet} />}
        {tab === "results" && (res && o ? (
          <div>
            <div className="stats">
              <Stat label="Receipts [kg/h]" value={fmt(o.total_in as number, 6)} />
              <Stat label="Dispatch + fuel + flare + losses [kg/h]" value={fmt(o.total_out as number, 6)} />
              <Stat label="Inventory change [kg/h]" value={fmt(o.inventory_change as number, 5)} />
              <Stat label="Unaccounted (raw data)" value={o.unaccounted === null ? "needs reconciliation"
                : `${fmt(o.unaccounted as number, 5)} kg/h (${fmt(o.unaccounted_pct_of_feed as number, 3)} %)`} />
            </div>
            <h3>Unit / tank balances (raw measurements)</h3>
            <table className="data compact"><thead><tr><th>Node</th><th className="num">In</th><th className="num">Out</th>
              <th className="num">Accumulation</th><th className="num">Imbalance</th><th className="num">Closure</th><th>Status</th></tr></thead>
              <tbody>{res.closure.nodes.map((n) => (
                <tr key={n.node_id}><td>{n.name}</td><td className="num">{fmt(n.inflow, 6)}</td><td className="num">{fmt(n.outflow, 6)}</td>
                  <td className="num">{fmt(n.accumulation, 5)}</td><td className="num">{fmt(n.imbalance, 4)}</td>
                  <td className="num">{n.closure_pct === null ? "—" : `${fmt(n.closure_pct, 5)} %`}</td>
                  <td><StatusBadge tone={n.status === "closed" ? "good" : n.status === "open" ? "warning" : "neutral"} label={n.status} /></td></tr>
              ))}</tbody></table>
            {Object.keys(res.closure.elements).length > 0 && (
              <>
                <h3>Element / component balances (boundary streams)</h3>
                <table className="data compact"><thead><tr><th>Element</th><th className="num">In [kg/h]</th><th className="num">Out [kg/h]</th>
                  <th className="num">Unaccounted</th><th className="num">Closure</th></tr></thead>
                  <tbody>{Object.entries(res.closure.elements).map(([k, e]) => (
                    <tr key={k}><td>{k}</td><td className="num">{fmt(e.in, 5)}</td><td className="num">{fmt(e.out, 5)}</td>
                      <td className="num">{fmt(e.unaccounted, 4)}</td><td className="num">{fmt(e.closure_pct, 5)} %</td></tr>))}</tbody></table>
              </>
            )}
            {res.reconciliation && (
              <>
                <h3>Data reconciliation (weighted least squares)</h3>
                <p>Global χ² test: γ = {fmt(res.reconciliation.global_test.gamma, 4)}, dof = {res.reconciliation.global_test.dof},
                  critical = {fmt(res.reconciliation.global_test.critical, 4)} →{" "}
                  <StatusBadge tone={res.reconciliation.global_test.passed === null ? "neutral"
                    : res.reconciliation.global_test.passed ? "good" : "critical"}
                  label={res.reconciliation.global_test.passed === null ? "no redundancy"
                    : res.reconciliation.global_test.passed ? "no gross error detected" : "gross error likely"} /></p>
                <table className="data compact"><thead><tr><th>Variable</th><th className="num">Measured</th><th className="num">σ</th>
                  <th className="num">Reconciled</th><th className="num">Adjustment</th><th className="num">|z|</th><th>Flags</th></tr></thead>
                  <tbody>{res.reconciliation.variables.map((v) => (
                    <tr key={v.kind + v.id}><td>{v.id}{v.kind === "inventory" ? " (Δ inventory)" : ""}</td>
                      <td className="num">{v.measured ? fmt(v.measured_value, 6) : "unmeasured"}</td>
                      <td className="num">{fmt(v.std, 3)}</td><td className="num strong">{fmt(v.reconciled, 6)}</td>
                      <td className="num">{fmt(v.adjustment, 4)}</td><td className="num">{fmt(v.normalized_adjustment, 3)}</td>
                      <td>{v.suspect && <StatusBadge tone="critical" label="suspect" />}
                        {!v.observable && <StatusBadge tone="serious" label="unobservable" />}
                        {v.measured && !v.redundant && <StatusBadge tone="neutral" label="non-redundant" />}</td></tr>))}</tbody></table>
                <ul className="small muted">{res.reconciliation.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
              </>
            )}
            <IssueList issues={[...res.closure.issues, ...(res.reconciliation?.issues ?? [])]} />
          </div>
        ) : <EmptyState title="Run the balance to see closure, element balances and reconciliation" />)}
      </Card>
    </div>
  );
}

function StreamsEditor({ net, onChange }: { net: Network; onChange: (n: Network) => void }) {
  const upd = (i: number, p: Partial<StreamIn>) => onChange({ ...net, streams: net.streams.map((s, k) => (k === i ? { ...s, ...p } : s)) });
  return (
    <div className="table-wrap">
      <table className="data edit">
        <thead><tr><th>ID</th><th>Name</th><th>From</th><th>To</th><th>Role</th><th>Mass flow [kg/h] (blank = unmeasured)</th>
          <th>σ [kg/h]</th><th>S [wt%]</th><th /></tr></thead>
        <tbody>{net.streams.map((s, i) => (
          <tr key={i}>
            <td><input value={s.id} aria-label="stream id" onChange={(e) => upd(i, { id: e.target.value })} /></td>
            <td><input value={s.name} aria-label="stream name" onChange={(e) => upd(i, { name: e.target.value })} /></td>
            <td><select value={s.source} aria-label="from" onChange={(e) => upd(i, { source: e.target.value })}>
              {net.nodes.map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}</select></td>
            <td><select value={s.target} aria-label="to" onChange={(e) => upd(i, { target: e.target.value })}>
              {net.nodes.map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}</select></td>
            <td><select value={s.role} aria-label="role" onChange={(e) => upd(i, { role: e.target.value })}>
              {ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
            <td><input type="number" step="any" value={s.mass_flow ?? ""} aria-label="mass flow" onChange={(e) =>
              upd(i, { mass_flow: e.target.value === "" ? null : parseFloat(e.target.value) })} /></td>
            <td><input type="number" step="any" value={s.std ?? ""} aria-label="std" onChange={(e) =>
              upd(i, { std: e.target.value === "" ? null : parseFloat(e.target.value) })} /></td>
            <td><input type="number" step="any" value={s.composition?.sulfur ?? ""} aria-label="sulfur" onChange={(e) => {
              const c = { ...(s.composition ?? {}) };
              if (e.target.value === "") delete c.sulfur; else c.sulfur = parseFloat(e.target.value);
              upd(i, { composition: c });
            }} /></td>
            <td><button type="button" className="link" aria-label="remove" onClick={() =>
              onChange({ ...net, streams: net.streams.filter((_, k) => k !== i) })}>✕</button></td>
          </tr>))}</tbody>
      </table>
      <button type="button" className="secondary" onClick={() => onChange({ ...net, streams: [...net.streams, {
        id: `s${net.streams.length + 1}`, name: "New stream", source: net.nodes[0]?.id ?? "", target: net.nodes[0]?.id ?? "",
        role: "intermediate", mass_flow: null }] })}>Add stream</button>
    </div>
  );
}

function NodesEditor({ net, onChange }: { net: Network; onChange: (n: Network) => void }) {
  const upd = (i: number, p: Partial<NodeIn>) => onChange({ ...net, nodes: net.nodes.map((s, k) => (k === i ? { ...s, ...p } : s)) });
  return (
    <div className="table-wrap">
      <table className="data edit">
        <thead><tr><th>ID</th><th>Name</th><th>Type</th><th>Inventory change [kg/h]</th><th>σ</th><th /></tr></thead>
        <tbody>{net.nodes.map((n, i) => (
          <tr key={i}>
            <td><input value={n.id} aria-label="node id" onChange={(e) => upd(i, { id: e.target.value })} /></td>
            <td><input value={n.name} aria-label="node name" onChange={(e) => upd(i, { name: e.target.value })} /></td>
            <td><select value={n.type} aria-label="node type" onChange={(e) => upd(i, { type: e.target.value })}>
              {NODE_TYPES.map((x) => <option key={x}>{x}</option>)}</select></td>
            <td>{n.type === "tank" ? <input type="number" step="any" value={n.inventory_change ?? ""} aria-label="inventory change"
              onChange={(e) => upd(i, { inventory_change: e.target.value === "" ? null : parseFloat(e.target.value) })} /> : "—"}</td>
            <td>{n.type === "tank" ? <input type="number" step="any" value={n.inventory_std ?? ""} aria-label="inventory std"
              onChange={(e) => upd(i, { inventory_std: e.target.value === "" ? null : parseFloat(e.target.value) })} /> : "—"}</td>
            <td><button type="button" className="link" aria-label="remove" onClick={() =>
              onChange({ ...net, nodes: net.nodes.filter((_, k) => k !== i) })}>✕</button></td>
          </tr>))}</tbody>
      </table>
      <button type="button" className="secondary" onClick={() => onChange({ ...net, nodes: [...net.nodes,
        { id: `n${net.nodes.length + 1}`, name: "New node", type: "unit" }] })}>Add node</button>
    </div>
  );
}
