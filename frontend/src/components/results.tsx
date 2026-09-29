// Result presentation: blended-property table with drill-down traceability, and specification reports.

import { useMemo, useState } from "react";
import type { PropertyResult, SpecReport, TraceDTO } from "../api/types";
import { fmt, fmtUnc } from "../lib/format";
import { toDisplay, unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";
import { Collapsible, ConfidenceBadge, IssueList, QualityTag, ResultStatusBadge, SpecBadge } from "./ui";

export function propertyLabel(r: { name: string; temperature: number | null }): string {
  return r.temperature === null || r.temperature === undefined ? r.name
    : `${r.name} @ ${fmt(r.temperature - 273.15, 4)} °C`;
}

function useDisplay() {
  const { units, prefs, propertyById } = useApp();
  return (r: PropertyResult, v: number | null, delta = false) =>
    toDisplay(units, prefs.units, propertyById[r.property_id], v, r.unit, delta);
}

export function PropertyResultsTable({ results, selected, onSelect }:
  { results: PropertyResult[]; selected?: string | null; onSelect?: (key: string) => void }) {
  const [query, setQuery] = useState("");
  const [onlyIssues, setOnlyIssues] = useState(false);
  const disp = useDisplay();
  const rows = useMemo(() => results.filter((r) =>
    (!query || `${r.name} ${r.property_id}`.toLowerCase().includes(query.toLowerCase())) &&
    (!onlyIssues || r.issues.some((i) => i.severity !== "info") || r.status !== "calculated")), [results, query, onlyIssues]);

  return (
    <div>
      <div className="toolbar">
        <input type="search" placeholder="Filter properties…" value={query} onChange={(e) => setQuery(e.target.value)}
          aria-label="filter properties" />
        <label className="check"><input type="checkbox" checked={onlyIssues}
          onChange={(e) => setOnlyIssues(e.target.checked)} /> only items needing attention</label>
        <span className="muted small">{rows.length} of {results.length}</span>
      </div>
      <div className="table-wrap">
        <table className="data results">
          <thead>
            <tr>
              <th>Property</th><th className="num">Value</th><th className="num">± U (k=2)</th><th>Unit</th>
              <th>Status</th><th>Confidence</th><th>Quality</th><th>Method</th><th className="num">Warnings</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const v = disp(r, r.value);
              const lo = disp(r, r.low);
              const hi = disp(r, r.high);
              const u = r.uncertainty?.expanded ?? null;
              const ud = disp(r, u, true);
              const warn = r.issues.filter((i) => i.severity !== "info").length;
              return (
                <tr key={r.key} className={selected === r.key ? "selected" : undefined}
                  onClick={() => onSelect?.(r.key)} tabIndex={0}
                  onKeyDown={(e) => { if (e.key === "Enter") onSelect?.(r.key); }}>
                  <td>{propertyLabel(r)}</td>
                  <td className="num strong">
                    {r.value !== null ? fmt(v.value) : r.status === "range" ? `${fmt(lo.value, 4)} – ${fmt(hi.value, 4)}` : "—"}
                  </td>
                  <td className="num" title={r.uncertainty?.lower_bound ? "lower bound: some input uncertainties are unknown" : undefined}>
                    {u !== null ? `${r.uncertainty?.lower_bound ? "≥ " : ""}${fmtUnc(ud.value)}` : "—"}</td>
                  <td>{unitLabel(v.unit)}</td>
                  <td><ResultStatusBadge value={r.status} /></td>
                  <td><ConfidenceBadge value={r.confidence} /></td>
                  <td><QualityTag value={r.quality} /></td>
                  <td className="small">{r.rule_name}</td>
                  <td className="num">{warn || ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function TraceView({ trace, depth = 0 }: { trace: TraceDTO; depth?: number }) {
  return (
    <div className="trace" style={{ marginLeft: depth * 12 }}>
      <div><strong>{trace.method_name}</strong>{trace.reference ? <span className="muted"> — {trace.reference}</span> : null}</div>
      {trace.equation && <code className="equation">{trace.equation}</code>}
      {trace.inputs.length > 0 && (
        <table className="data compact">
          <thead><tr><th>Input</th><th className="num">Value</th><th>Unit</th><th>Quality</th></tr></thead>
          <tbody>{trace.inputs.map((i, k) => (
            <tr key={k}><td>{i.label}</td><td className="num">{fmt(i.value)}</td><td>{i.unit ?? ""}</td>
              <td>{i.quality ?? ""}</td></tr>
          ))}</tbody>
        </table>
      )}
      {trace.children.map((c, k) => (
        <Collapsible key={k} title={`derived input: ${c.method_name}`}><TraceView trace={c} depth={depth + 1} /></Collapsible>
      ))}
    </div>
  );
}

export function PropertyDetail({ result }: { result: PropertyResult }) {
  const disp = useDisplay();
  const v = disp(result, result.value);
  const calc = disp(result, result.calculated_value);
  const ue = disp(result, result.uncertainty?.expanded ?? null, true);
  return (
    <div className="detail">
      <h3>{propertyLabel(result)}</h3>
      <div className="detail-grid">
        <div><span className="muted">Value</span><div className="big">{fmt(v.value)} {unitLabel(v.unit)}</div>
          {ue.value !== null && <div className="small">
            {result.uncertainty?.lower_bound ? `U ≥ ${fmtUnc(ue.value)} (k = 2, lower bound)` : `± ${fmtUnc(ue.value)} (k = 2)`}</div>}</div>
        <div><span className="muted">Status</span><div><ResultStatusBadge value={result.status} /></div></div>
        <div><span className="muted">Confidence</span><div><ConfidenceBadge value={result.confidence} /></div></div>
        <div><span className="muted">Quality</span><div><QualityTag value={result.quality} /></div></div>
        {result.basis && <div><span className="muted">Blending basis</span><div>{result.basis}</div></div>}
        {result.calculated_value !== null && result.status === "measured" && (
          <div><span className="muted">Calculated (for comparison)</span><div>{fmt(calc.value)} {unitLabel(calc.unit)}</div></div>
        )}
      </div>
      <p><strong>Method:</strong> {result.rule_name}{result.reference ? ` — ${result.reference}` : ""}</p>
      {result.equation && <code className="equation">{result.equation}</code>}
      {result.uncertainty && (
        <p className="small"><strong>Uncertainty basis:</strong> {result.uncertainty.basis}</p>
      )}
      {result.missing_components.length > 0 && (
        <p><strong>Missing data for:</strong> {result.missing_components.join(", ")}</p>
      )}
      {result.assumptions.length > 0 && (
        <>
          <h4>Assumptions & caveats</h4>
          <ul>{result.assumptions.map((a, k) => <li key={k}>{a}</li>)}</ul>
        </>
      )}
      <h4>Warnings</h4>
      <IssueList issues={result.issues} />
      {result.trace && (
        <>
          <h4>Calculation trace</h4>
          <TraceView trace={result.trace} />
        </>
      )}
    </div>
  );
}

export function SpecReportTable({ report }: { report: SpecReport }) {
  const { units, prefs, propertyById } = useApp();
  return (
    <div>
      <p>Overall: <SpecBadge value={report.status} /> <span className="muted">{report.spec_name}</span></p>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th>Property</th><th className="num">Min</th><th className="num">Max</th><th className="num">Value</th>
            <th className="num">± U</th><th>Unit</th><th>Verdict</th><th>Note</th></tr></thead>
          <tbody>
            {report.checks.map((c, k) => {
              const def = propertyById[c.property_id];
              const d = (x: number | null, delta = false) => toDisplay(units, prefs.units, def, x, c.unit, delta);
              const val = c.value !== null ? fmt(d(c.value).value)
                : c.low !== null ? `${fmt(d(c.low).value, 4)} – ${fmt(d(c.high).value, 4)}` : "—";
              return (
                <tr key={k}>
                  <td>{c.name}{c.temperature ? ` @ ${fmt(c.temperature - 273.15, 3)} °C` : ""}</td>
                  <td className="num">{fmt(d(c.min).value)}</td><td className="num">{fmt(d(c.max).value)}</td>
                  <td className="num strong">{val}</td>
                  <td className="num">{c.uncertainty_lower_bound && c.expanded_uncertainty !== null ? "≥ " : ""}
                    {fmtUnc(d(c.expanded_uncertainty, true).value)}</td>
                  <td>{unitLabel(d(c.value ?? c.min ?? c.max).unit)}</td>
                  <td><SpecBadge value={c.status} /></td>
                  <td className="small muted">{c.message}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
