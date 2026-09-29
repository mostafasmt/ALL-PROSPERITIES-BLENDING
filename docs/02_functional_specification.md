# 02 - Functional specification

Status column: **P1** = implemented in Phase 1, **P2+** = planned (see [10_roadmap.md](10_roadmap.md)).

## 1. Users and use cases

| Actor | Typical use |
|---|---|
| Blending / planning engineer | Build product blends, check specs, optimise cost, compare scenarios |
| Process / technologist | Assay work, cut yields, hydrotreater and reaction what-ifs, unit balances |
| Laboratory / quality | Enter and import measured data, compare measured and calculated properties |
| Mass-balance / accounting engineer | Refinery closure, reconciliation, gross-error detection |
| Reviewer / auditor | Trace any number to its inputs, re-run historic calculations, read the audit log |

## 2. Materials and streams

| ID | Requirement | Status |
|---|---|---|
| M-1 | A material has a unique ID (per project), name, category (pure component, pseudo-component, mixture, crude oil, condensate, refinery stream, intermediate, product cut, blendstock, product, blend, gas, additive, chemical, catalyst, water, solid, utility), phase (gas, liquid, solid, multiphase, unknown), stream role, description and tags. | P1 |
| M-2 | Stream roles: feed (entering), product (leaving), intermediate (produced and consumed), recycle, blend component, stored, fuel, flare, loss, utility, effluent. | P1 |
| M-3 | A property value records value, unit, quality, confidence, uncertainty, source (kind, reference, method), conditions (temperature, pressure) and the entered unit. Values are stored in canonical units; the entered value and unit are kept for display and audit. | P1 |
| M-4 | Several values of the same property at different temperatures are allowed (for example viscosity at 40 °C and 100 °C). | P1 |
| M-5 | Distillation curves of type TBP, D2892, D5236, D5177 (treated as D5236-equivalent, with a warning), D86, D1160 (with pressure), D2887 and D7169 (SimDist) on a volume or mass basis. | P1 |
| M-6 | Property distribution curves (for example sulfur, density or viscosity against mid-percent distilled) for assays. | P1 |
| M-7 | Pure components can be linked to the component database (Tc, Pc, ω, Cp, ΔHf, safety data). | P1 |
| M-8 | Every save creates a new material version with actor and note; old versions stay readable. | P1 |
| M-9 | Import from CSV (long or wide layout), XLSX (`materials` and `distillation` sheets) and JSON; the import report lists warnings such as unknown columns or out-of-range values. | P1 |
| M-10 | Input validation: hard physical limits reject impossible values (negative absolute temperature, fractions above 100 %); typical-range limits produce warnings; consistency checks run across properties (pour point more than 3 K above cloud point, MON above RON, LHV above HHV, LFL above UFL, flash point above the boiling range, density inconsistent with SG or API). | P1 |
| M-11 | A material may be defined by a composition of other materials (mass, volume or mole basis, ≤ 100 %); its properties are calculated with the blend engine. | P1 |
| M-12 | LIMS connectors and per-lab assay management. | P2+ |

## 2a. Material catalog

See [11_material_catalog.md](11_material_catalog.md) for content, sources and formats.

| ID | Requirement | Status |
|---|---|---|
| C-1 | An application-wide catalog of materials that is not a fixed list: built-in data packs (pure compounds, petroleum product templates, gases and mixtures, utilities and chemicals, catalysts and additives, samples), the compound database, plugins, data packs from `APB_CATALOG_PATH`, and user entries. | P1 |
| C-2 | Search by name, synonym, CAS, formula, tag, product type and refinery section; filters (facets with counts) by category, phase, product type, chemical family and source; property-range filter in any unit of the property; "has property", "complete only" and "hide templates" filters; sorting and paging. | P1 |
| C-3 | Free selection of any number of entries of any kind (for example kerosene + asphalt + hydrogen + a custom material + a pseudo-component) for a blend, an optimisation, a cut analysis or a project. | P1 |
| C-4 | Custom materials with category, phase, product type, family, CAS (check digit validated), formula, synonyms, refinery sections, composition, properties with units and provenance, notes and references. Unknown properties may be left out and added or estimated later. Built-in entries are read-only and can be duplicated for editing. | P1 |
| C-5 | Import from CSV/XLSX/JSON with a row-by-row preview; units are validated against each property's dimension and composition rows against wt%/vol%/mol% (one basis per material); quality, confidence, uncertainty and source are preserved. Export as JSON pack, CSV or XLSX. | P1 |
| C-6 | Property completeness per material against a profile for its kind: known, correlated, estimated, unreliable, missing; score and readiness. Incomplete materials can be used, but a blend preflight lists the gaps and requires explicit acknowledgement. | P1 |
| C-7 | Estimation of missing properties by registered correlations (preview, then apply to editable entries); estimates never overwrite data and carry their method, reference and uncertainty. | P1 |
| C-8 | Pure compounds from the compound database (~70 000 compounds) with source-labelled properties, including liquefied (saturated liquid at 15 °C) variants of gases. | P1 |
| C-9 | Pseudo-components from any material with a distillation curve (equal intervals or cut points), saved to the catalog with their parent. | P1 |
| C-10 | Extensible without core changes: plugins (`apb.plugins` entry points or `APB_PLUGINS`) add properties, rules, estimators, completeness profiles, vocabularies, materials and reactions; failures are reported, not fatal. | P1 |
| C-11 | Catalog persisted in the database with a property-value index for range search; schema managed by Alembic migrations (SQLite now, PostgreSQL ready). | P1 |

## 3. Property framework

134 properties in 16 groups: physical, thermal, thermodynamic, transport, volatility, distillation, cold flow,
safety, fuel quality, elemental, hydrocarbon types, metals, contaminants, residue, stability, compatibility -
including SARA, CCR/MCR/Ramsbottom, ash, sediment, volatile matter and fixed carbon, penetration and softening
point, acidity/basicity, bromine and diene values, pH, dissolved solids, oil-in-water, surface area and pore volume.
Each definition also states its **phase applicability** (any phase, same phase, condensed, liquid or gas): a
blend of phases outside that scope reports the property as not applicable instead of computing it.
Each definition specifies the dimension, canonical and display units, the default blending rule and accepted
alternatives, blend confidence, caveats, test methods, hard and typical limits, temperature dependence and
aliases. The full catalogue is available at `GET /api/v1/properties` and in the UI (Help page).

## 4. Blending

| ID | Requirement | Status |
|---|---|---|
| B-1 | Recipes on mass, volume or mole basis, as fractions (%, fraction) or absolute amounts/flows (kg, t, m³, bbl, kmol and per-hour forms); conversion between bases uses component densities and molecular weights. | P1 |
| B-2 | Batch and continuous (flow) blending; recursive blends (a blend may contain blends, up to depth 10). | P1 |
| B-3 | For each property: rule selection (default or user override), consistent temperature handling (ASTM D341 conversion when two viscosity points exist), blending, derived-property recomputation, uncertainty propagation, confidence grading and a calculation trace. | P1 |
| B-4 | Missing data: the result is reported as a range with the missing component at the property's plausible bounds, or as `missing` when the missing share exceeds 50 %. The missing components are always named. | P1 |
| B-5 | Properties without a valid mixing rule (autoignition, fire point, oxidation stability, ...) are reported `not_blendable` with guidance. | P1 |
| B-6 | Measured blend values override calculated ones; a disagreement beyond the combined uncertainty is flagged. | P1 |
| B-7 | Optional volumetric shrinkage (API MPMS 12.3) for light hydrocarbons blended into crude. | P1 |
| B-8 | Crude and fuel-oil compatibility check (Wiehe oil compatibility model). | P1 |
| B-9 | Blending of distillation curves (in TBP space) and of property curves. | P1 |
| B-10 | Specification check with uncertainty-aware verdicts; built-in illustrative spec sets (EN 590, EN 228, Jet A-1, ISO 8217 RMG 380) and user-defined specs. | P1 |
| B-11 | Minimum-cost optimisation with component availability bounds, total amount and spec constraints; infeasibility diagnosis; post-check with the full engine. | P1 |
| B-12 | Non-linear optimisation for interaction-model properties; multi-period blending with tank inventories. | P2+ |
| B-13 | Scenario save, reload and comparison. | P1 |

## 5. Distillation

| ID | Requirement | Status |
|---|---|---|
| D-1 | Curve validation (monotonicity, range, duplicates) with isotonic reconciliation of non-monotone data. | P1 |
| D-2 | Monotone interpolation (PCHIP); extrapolation with the Riazi distribution model, always flagged. | P1 |
| D-3 | Conversions: D86↔TBP (Daubert 1994, Riazi-Daubert 1986), D1160→AET (Maxwell-Bonnell), SimDist≈TBP (mass basis, flagged). | P1 |
| D-4 | Smoothing (Riazi fit) on request. | P1 |
| D-5 | Curve blending for any mix of curve types. | P1 |
| D-6 | Characterisation into pseudo-components (Tb, SG, MW, Tc, Pc, ω). | P1 |
| D-7 | Cut yields (vol% and wt%) with uncertainty from cut-point temperature uncertainty; cut properties by blending slices; correlated cut properties clearly labelled; assay-closure check against whole-crude data. | P1 |
| D-8 | Cuts can be saved as materials and blended. | P1 |
| D-9 | Fractionation tails (overlap between adjacent cuts); API TDB D1160 low-end correction; D86 at reduced pressure. | P2+ |

## 6. Reactions

| ID | Requirement | Status |
|---|---|---|
| R-1 | Parse formulas (charges, hydrates, phase tags, lumps) and reactions; automatic balancing with exact rational arithmetic; atom, charge and mass residual checks. | P1 |
| R-2 | Thermochemistry: ΔH°, ΔS°, ΔG°, K(T) with Cp(T); flagged extrapolation outside Cp validity. | P1 |
| R-3 | Conversion reactor (conversion or extent per reaction, key species); equilibrium reactor (Gibbs minimisation; exact single-reaction solution); kinetic PFR/batch (power-law or reversible, Arrhenius, catalyst deactivation). | P1 |
| R-4 | Conversion, selectivity, yield and heat duty; element/charge/mass/energy balance diagnostics on every run. | P1 |
| R-5 | Lumped hydrotreater (HDS/HDN, n-th order) with H2 consumption and exact S/N/mass balances. | P1 |
| R-6 | Library of 27 refinery reactions (hydrotreating, hydrocracking, FCC, reforming, isomerisation, alkylation, polymerisation, Claus/SRU, amine treating, hydrogen production, combustion, oxidation, reduction). | P1 |
| R-7 | Lumped kinetic unit models (FCC 4/10-lump, reformer, hydrocracker yield vectors) calibrated to plant data. | P2+ |

## 7. Refinery balance

| ID | Requirement | Status |
|---|---|---|
| F-1 | Network of nodes (receipt, dispatch, unit, tank, blender, mixer, splitter, header, flare, combustion, loss, utility) and streams with roles, flows, uncertainties and compositions. | P1 |
| F-2 | Closure: overall (feeds + utilities in vs products, fuel, flare, losses, utilities out, inventory change), per node, and per element or component. | P1 |
| F-3 | Reconciliation by weighted least squares with unmeasured-flow elimination; global χ² test; measurement test; observability and redundancy classification. | P1 |
| F-4 | Tracking of material from entrance to exit via stream roles and the flow diagram. | P1 |
| F-5 | Component-level reconciliation (bilinear), time-series and tank gauging. | P2+ |

## 8. Thermodynamics

PR and SRK EOS with k_ij; PT flash with stability test; Psat; bubble and dew points (engine only in
Phase 1); NRTL and Wilson activity models with user parameters (P1). CPA, UNIFAC, three-phase flash and petroleum pseudo-component
flash are planned (P2+).

## 9. Traceability, reproducibility and audit

| ID | Requirement | Status |
|---|---|---|
| T-1 | Every calculation stores its self-contained canonical input, a SHA-256 input hash, the engine version, the result, the duration and the actor. | P1 |
| T-2 | Any stored calculation can be re-run; the new result is compared structurally with the stored one ("reproduced exactly" or a list of differences). | P1 |
| T-3 | An append-only audit log records create, update, delete, import, calculate and export events. | P1 |
| T-4 | Each result carries a nested calculation trace (method, equation, reference, inputs with quality, parameters and intermediates). | P1 |
| T-5 | Authentication, roles and electronic signatures. | P2+ |

## 10. User interface

Dashboard; material library (search, edit, import, version history); blend calculator (recipe editor,
options, results table with detail panel, specification, distillation, composition, scenario comparison,
issues); optimiser; distillation and assays (cuts, curve tools); reactions; thermodynamics; refinery balance
(flow diagram, closure, reconciliation); history and audit (re-run, diff); settings (display units per
dimension, theme, language, actor name); help (reading results, methods, property catalogue). Warnings panel
available on every page. Exports: CSV, XLSX, JSON, print-to-PDF. Internationalisation-ready (string
catalogue). See [07_ui_wireframes.md](07_ui_wireframes.md).

## 11. Non-functional requirements

| Area | Requirement |
|---|---|
| Accuracy | Methods from recognised literature or standards; acceptance limits in the validation report. |
| Transparency | No silent defaults: assumptions are listed on every result that uses them. |
| Performance | A blend of 10 components and about 30 properties in under 100 ms on a laptop; cut analysis in under 1 s. |
| Robustness | Input size limits (uploads, row counts, recursion depth); structured error envelope; no stack traces to clients. |
| Security | CSV formula-injection protection; strict JSON schemas; parameterised SQL (ORM); CORS configurable. Authentication in P2. |
| Testability | Engine usable without the server; golden files; property-based tests; benchmarks against reference software. |
| Portability | Python ≥ 3.11, Node ≥ 18; SQLite by default and any SQLAlchemy URL (PostgreSQL) by configuration. |
