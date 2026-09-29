import { useMemo, useState } from "react";
import { Card, ConfidenceBadge, QualityTag } from "../components/ui";
import { t } from "../i18n";
import { useApp } from "../state/AppContext";

export default function Help() {
  const { properties, rules } = useApp();
  const [q, setQ] = useState("");
  const list = useMemo(() => properties.filter((p) => !q || `${p.name} ${p.id} ${p.aliases.join(" ")}`.toLowerCase()
    .includes(q.toLowerCase())), [properties, q]);
  return (
    <div className="page">
      <h1>{t("nav.help")}</h1>
      <div className="grid-2">
        <Card title="Reading results">
          <p>Every number carries:</p>
          <ul>
            <li><strong>Quality</strong> – where it comes from: <QualityTag value="measured" /> <QualityTag value="reference" />{" "}
              <QualityTag value="calculated" /> <QualityTag value="correlated" /> <QualityTag value="estimated" />{" "}
              <QualityTag value="assumed" />. A result is never better evidenced than its weakest input.</li>
            <li><strong>Confidence</strong> – how far to trust it: <ConfidenceBadge value="high" /> <ConfidenceBadge value="medium" />{" "}
              <ConfidenceBadge value="low" /> <ConfidenceBadge value="unreliable" />.</li>
            <li><strong>± U</strong> – expanded uncertainty (k = 2, ≈ 95 %) from input uncertainties and the method's own allowance.
              If some inputs have no stated uncertainty, the value is a <em>lower bound</em> and says so.</li>
            <li><strong>Status</strong> – calculated, measured (override), <em>range</em> (a component lacks data; bounds use the
              plausible range of the property), missing, not blendable (must be measured), error.</li>
          </ul>
          <p>Click any row of a result table to see the method, equation, reference, assumptions, warnings and the full input trace.</p>
        </Card>
        <Card title="Key methods">
          <ul className="small">
            <li>Density / SG: ideal volumetric mixing (optional API MPMS 12.3 shrinkage); API is derived from blended SG.</li>
            <li>Viscosity: Refutas blending number (mass), Chevron index (volume), or Arrhenius; ASTM D341 for temperature.</li>
            <li>RVP: Chevron index RVP<sup>1.25</sup>; flash point: Wickey–Chittenden or Hu–Burns; pour/cloud: Hu–Burns indices.</li>
            <li>Octane/cetane: linear (ideal) with explicit LOW confidence, or pairwise interaction coefficients.</li>
            <li>Distillation: blending in TBP space; D86↔TBP by Daubert (1994) or Riazi–Daubert (1986); D1160 AET by Maxwell–Bonnell.</li>
            <li>Characterisation: constant Watson K closure, Riazi–Daubert MW, Kesler–Lee critical properties.</li>
            <li>Thermo: Peng–Robinson / SRK, Michelsen stability, Rachford–Rice; NRTL/Wilson.</li>
            <li>Reactions: rational balancing, ΔH/ΔG with Poling Cp(T), Gibbs-minimisation equilibrium, kinetic PFR/batch, lumped HDS.</li>
            <li>Balances: WLS reconciliation with Crowe projection; χ² global test and measurement test.</li>
          </ul>
          <p className="small">Full methodology: <code>docs/03_scientific_methodology.md</code>. API: <a href="/api/docs">/api/docs</a>.</p>
        </Card>
      </div>
      <Card title={`Property catalogue (${properties.length}) and blending rules (${rules.length})`}>
        <input type="search" placeholder="Search properties…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="search" />
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Property</th><th>Unit</th><th>Default rule</th><th>Confidence</th><th>Caveats</th><th>Test methods</th></tr></thead>
            <tbody>{list.map((p) => (
              <tr key={p.id}><td><strong>{p.name}</strong><div className="muted small">{p.id}</div></td><td>{p.canonical_unit}</td>
                <td>{p.default_rule}{p.alternative_rules.length ? <div className="muted small">alt: {p.alternative_rules.join(", ")}</div> : null}</td>
                <td><ConfidenceBadge value={p.blend_confidence} /></td><td className="small">{p.blend_notes.join(" ")}</td>
                <td className="small">{p.standards.join(", ")}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
