# 01 - Executive summary

**APB (All-Properties Blending) Workbench** is a browser-based engineering application for describing
materials and refinery streams, blending them, checking products against specifications, working with
distillation assays, simulating reactions and closing refinery mass balances. Its guiding rule is that
**every number is traceable**: each result carries its value, unit, method, reference, data quality,
confidence, uncertainty, assumptions, warnings and the full chain of inputs it was calculated from.

## What Phase 1 delivers

| Area | Delivered |
|---|---|
| Materials & streams | Materials with IDs, categories, phases, stream roles (feed, product, intermediate, recycle, blend component, stored, fuel, flare, loss, utility, effluent), 134 catalogued properties in 16 groups with phase applicability, compositions, distillation curves (TBP/D2892, D5236, D5177, D86, D1160, D2887, D7169), property distribution curves, versioning. Import from CSV (long or wide layout), XLSX and JSON. |
| Material catalog | An extensible catalog (193 built-in entries: 111 pure compounds, 36 petroleum product/stream templates, 12 gas and liquid mixtures, utilities, chemicals, catalysts, additives, samples) plus any of ~70 000 compounds on demand, custom materials, imports and assay pseudo-components; search, facets and property-range filters; completeness per material; correlation estimates for missing properties; blend preflight; plugins and data packs extend it without code changes. See [11](11_material_catalog.md). |
| Blending | Mass, volume and mole bases; 20 blending rules (linear, index methods such as Refutas, Chevron, Wickey-Chittenden, Hu-Burns, RVP index, Lorentz-Lorenz, Le Chatelier, interaction models); derived properties recomputed from blended primitives; recursive (multi-stage) blends; missing-data ranges; measured overrides; shrinkage (API MPMS 12.3); crude compatibility (Wiehe). |
| Uncertainty | Linear GUM and Monte Carlo propagation; lower-bound flag when inputs lack uncertainty; specification verdicts `pass / marginal / fail / unknown` that account for the uncertainty band. |
| Optimisation | Minimum-cost blending by linear programming. Index rules are linearised exactly, infeasible problems are diagnosed with an elastic LP, and results are re-checked with the full engine. |
| Distillation | Monotone interpolation, flagged Riazi extrapolation, reconciliation of non-monotone data, D86↔TBP (Daubert 1994, Riazi-Daubert 1986), D1160 AET (Maxwell-Bonnell), curve blending in TBP space, characterisation into pseudo-components, cut yields and properties with yield uncertainty and assay-closure checks. |
| Thermodynamics | 55-component database (critical constants, ideal-gas Cp, formation properties, safety data), Peng-Robinson and SRK, stability-tested PT flash, NRTL and Wilson (bubble/dew points in the engine; API endpoint planned). |
| Reactions | Formula parser, automatic balancing (exact rational arithmetic), ΔH/ΔG/K(T), conversion, equilibrium (Gibbs minimisation) and kinetic (PFR/batch, deactivation) reactors, lumped hydrotreater (HDS/HDN) with exact S/N/mass balances, 27-reaction refinery library. Every reactor verifies element, charge, mass and (when data allow) energy balances. |
| Refinery | Network model, overall/node/element balance closure, weighted-least-squares reconciliation, χ² global test, measurement test, observability and redundancy. |
| Software | Python engine with no web dependencies, FastAPI server, SQLite persistence (PostgreSQL-ready, Alembic migrations), append-only audit log, calculation history with SHA-256 input hashes and one-click re-run, React/TypeScript UI with light/dark themes and display-unit preferences, exports to CSV/XLSX/JSON and print-to-PDF. |
| Quality | 439 backend tests (unit, property-based, golden, benchmark, integration, API) with 94 % branch coverage and 100 % on input validation; 70 frontend tests; a regenerable validation report (40 checks against CoolProp, NIST-JANAF, NBS and Poling et al.). |

## How to read the results

* **Quality** says where a number comes from (measured, reference, calculated, correlated, estimated, assumed).
  A result is never better evidenced than its weakest input.
* **Confidence** says how far to trust it (high, medium, low, unreliable).
* **± U** is the expanded uncertainty (k = 2). When some inputs have no stated uncertainty the value is a
  *lower bound* and is shown as `≥ U`.
* **Status** distinguishes calculated values from measured overrides, ranges (incomplete data), missing values
  and properties that are *not blendable* (for example autoignition temperature). The engine never averages
  a property that should not be averaged and never fills a gap with an unlabelled number.

## What it is not (yet)

Phase 1 is a single-tenant engineering workbench, not a plant-wide production system. Octane and cetane
blend linearly unless the user supplies interaction coefficients, and the result is labelled LOW confidence.
Specification sets are illustrative subsets of public standards. The cubic equations of state are not suitable
for water, amine or glycol systems. Before operational use, predictions should be checked against the site's
own blend and assay history. Details are in [09_assumptions_limitations.md](09_assumptions_limitations.md), and
the planned work is in [10_roadmap.md](10_roadmap.md).

## Document map

| # | Document |
|---|---|
| 01 | Executive summary (this document) |
| 02 | [Functional specification](02_functional_specification.md) |
| 03 | [Scientific methodology](03_scientific_methodology.md) |
| 04 | [Architecture](04_architecture.md) |
| 05 | [Data model](05_data_model.md) |
| 06 | [API specification](06_api_specification.md) |
| 07 | [UI wireframes](07_ui_wireframes.md) |
| 08 | [Validation report](08_validation_report.md) (generated) |
| 09 | [Assumptions and limitations](09_assumptions_limitations.md) |
| 10 | [Roadmap](10_roadmap.md) |
| 11 | [Material catalog](11_material_catalog.md) |
