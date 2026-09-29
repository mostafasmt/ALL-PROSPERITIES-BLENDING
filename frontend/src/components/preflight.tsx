// Blend preflight: what the blend will be able to calculate before it runs. Blocking errors (e.g. vol% of a gas
// with a liquid) stop the run; warnings (incomplete or estimated components, properties missing for some
// components) must be acknowledged explicitly before the blend is calculated.

import type { PreflightResult } from "../api/catalog";
import { humanize } from "../api/catalog";
import { CompletenessMeter } from "./completeness";
import { Collapsible, StatusBadge } from "./ui";

export function PreflightPanel({ result, onProceed, onCancel }: {
  result: PreflightResult; onProceed: () => void; onCancel: () => void;
}) {
  const count = (s: string) => result.coverage.filter((c) => c.status === s).length;
  const partial = result.coverage.filter((c) => c.status === "partial");
  const na = result.coverage.filter((c) => c.status === "not_applicable");
  return (
    <section className={result.ok ? "preflight notice" : "preflight notice blocking"} aria-label="blend preflight" role="region">
      <h3>{result.ok ? "Check before blending" : "This blend cannot be calculated as entered"}</h3>
      {result.errors.length > 0 && (
        <ul className="issue-list">{result.errors.map((e) => (
          <li key={e.code + e.message} className="issue issue-error"><StatusBadge tone="critical" label="error" />
            <span className="issue-msg">{e.message}</span><code className="issue-code">{e.code}</code></li>
        ))}</ul>
      )}
      {result.warnings.length > 0 && (
        <ul className="issue-list">{result.warnings.map((w, i) => (
          <li key={i} className="issue issue-warning"><StatusBadge tone="warning" label="warning" />
            <span className="issue-msg">{w.message}</span><code className="issue-code">{w.code}</code></li>
        ))}</ul>
      )}
      <table className="data compact">
        <thead><tr><th>Component</th><th>Phase</th><th className="num">Amount</th><th>Completeness</th><th>Missing required</th></tr></thead>
        <tbody>{result.components.map((c) => (
          <tr key={c.material_id}><td>{c.name}</td><td>{c.phase}</td><td className="num">{c.amount} {c.unit}</td>
            <td><CompletenessMeter summary={c} compact /></td>
            <td className="small">{c.missing_required.map(humanize).join(", ") || "—"}</td></tr>
        ))}</tbody>
      </table>
      <p className="small">Property coverage: {count("complete")} complete · {count("partial")} missing for some components
        (reported as a range or omitted) · {count("missing")} missing for all · {count("not_applicable")} not applicable to
        the phases present.</p>
      {partial.length > 0 && (
        <Collapsible title={`Properties missing for some components (${partial.length})`}>
          <ul className="small">{partial.map((c) => <li key={c.property_id}><strong>{c.name}</strong>: missing for {c.missing.join(", ")}</li>)}</ul>
        </Collapsible>
      )}
      {na.length > 0 && (
        <Collapsible title={`Not applicable to this phase mix (${na.length})`}>
          <ul className="small">{na.map((c) => <li key={c.property_id}><strong>{c.name}</strong>: {c.reason}</li>)}</ul>
        </Collapsible>
      )}
      <div className="row">
        {result.ok && <button type="button" onClick={onProceed}>Acknowledge warnings and run</button>}
        <button type="button" className="secondary" onClick={onCancel}>{result.ok ? "Cancel" : "Close"}</button>
      </div>
    </section>
  );
}
