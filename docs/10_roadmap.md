# 10 - Roadmap

Phase 1 (this delivery) provides the foundation: data model, provenance, units, the blending engine with
uncertainty, specs and optimisation, distillation and characterisation, thermodynamics, reactions, refinery
balance and reconciliation, persistence with reproducibility and audit, the web UI, tests and documentation -
plus an extensible material catalog (data packs, compound database, custom materials, imports, completeness,
estimation, pseudo-components, plugins) with Alembic-managed persistence.
The phases below are ordered by value to engineering users and by dependency. Items within a phase can be
re-prioritised.

## Phase 2 - Accuracy from site data (calibration)

| Item | Why |
|---|---|
| Interaction-coefficient fitting from measured blends (octane, cetane, pour/cloud, RVP) with cross-validation | Removes the largest known blending error (B2) |
| Method-uncertainty calibration: replace engineering defaults with residual statistics from site history | Evidence-based uncertainty bands (D3) |
| Ethanol/oxygenate RVP and octane blending models | Gasoline pools with ethanol are strongly non-ideal |
| API TDB D1160 low-end correction, D86 at reduced pressure, Watson-K correction in Maxwell-Bonnell | Closes C2 |
| Fractionation tail model for cuts (gap/overlap from column data) | Closes C6 |
| Bubble/dew-point endpoints and UI; kinetic-reactor UI form | Exposes engine features already built |
| Assay library: import from common assay formats, assay blending by cuts, versioned assays per provider | Faster crude evaluation |
| Catalog: more measured reference data packs (for example public crude assays), per-site "approved" catalog views, catalog entry version history in the UI | Moves users from generic templates to site data |

## Phase 3 - Multi-user and enterprise

| Item | Why |
|---|---|
| Authentication (OIDC), roles (viewer, engineer, approver), per-project permissions | Closes S1 |
| PostgreSQL as default in deployment (Alembic migrations already exist), backups | Concurrency and durability |
| Electronic approval of scenarios and specs, with signed audit entries | Regulated product release workflows |
| LIMS / historian connectors (read-only first) | Measured data without manual import |
| Docker images and a Helm chart; health and readiness probes; structured-log shipping | Operations |
| PDF report generator (templated, with provenance appendix) | Replaces print-to-PDF |
| Additional UI languages | Internationalisation (the i18n structure exists) |

## Phase 4 - Process depth

| Item | Why |
|---|---|
| CPA and UNIFAC; three-phase flash; petroleum pseudo-component flash using the characterisation | Closes T2 and T3; sour water, amine and glycol systems |
| Fugacity-based chemical equilibrium; adiabatic and non-isothermal reactors | Closes R1 and R2 |
| Lumped unit models (FCC, reformer, hydrocracker, delayed coker) with yield vectors calibrated to plant data | Refinery-wide what-ifs |
| Bilinear (component) data reconciliation and time-series reconciliation with tank gauging | Closes F3; production accounting |
| Non-linear and multi-period blend optimisation (tanks, inventories, schedules) | Planning and scheduling use cases |

## Phase 5 - Extensibility ecosystem

| Item | Why |
|---|---|
| Plugin validation harness (each plugin's properties, rules and estimators checked against reference cases before loading); plugin hooks for unit models and specs (properties, rules, estimators, profiles, vocabularies, materials and reactions are already pluggable) | Site-specific methods without forking |
| Scripting and notebook integration (the engine is already a library; add a thin client for the REST API) | Batch studies |
| Event hooks (calculation finished, spec failed) to external systems | Integration |

## Engineering hygiene (continuous)

* Keep the validation report in CI and fail the build on any regression beyond its acceptance limits.
* Extend the golden data sets with each validated site case (anonymised).
* Maintain the reference data build scripts (`build_component_db.py`, `build_samples.py`, `build_catalog.py`) and
  pin reference library versions.
* Review the property catalogue's caveats and method uncertainties annually against new literature and standard editions.
