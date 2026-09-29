# 07 - UI wireframes

The Phase 1 UI is implemented. This document gives the layout conventions, a wireframe for each main screen, and
screenshots of the running application with the illustrative sample data.

## 1. Shell and conventions

```
┌──────────────┬──────────────────────────────────────────────────────────────────────┐
│ APB          │ Project: Demo refinery                           [Warnings & errors 2] │  ← sticky top bar
│ Blending     ├──────────────────────────────────────────────────────────────────────┤
│ Workbench    │  Page title                                                           │
│              │  ┌ Card ─────────────────────────────── [primary] [secondary] ┐       │
│ ◧ Dashboard  │  │ form grid / table / chart                                   │       │
│ ▤ Materials  │  └─────────────────────────────────────────────────────────────┘       │
│ ⊕ Blend      │  ┌ Results card ──────────────────── [CSV][XLSX][JSON][PDF] ─┐       │
│ ⌖ Optimise   │  │ calc id · input hash · engine · duration                    │       │
│ ⫶ Distill.   │  │ [Tab][Tab][Tab]                                             │       │
│ ⇌ Reactions  │  │ ┌ table (filter, attention) ──────┐ ┌ detail panel ────────┐ │       │
│ ∿ Thermo     │  │ │ row → click → detail            │ │ method, equation,    │ │       │
│ ⧉ Refinery   │  │ │                                 │ │ uncertainty basis,   │ │       │
│ ↺ History    │  │ │                                 │ │ assumptions, trace   │ │       │
│ ⚙ Settings   │  │ └─────────────────────────────────┘ └──────────────────────┘ │       │
│ ? Help       │  └─────────────────────────────────────────────────────────────┘       │
└──────────────┴──────────────────────────────────────────────────────────────────────┘
                                                               Issues drawer slides in →
```

Conventions:

* **Every number shows its evidence.** Tables have Value, ± U (k = 2, `≥` when it is a lower bound), Unit,
  Status, Confidence and Quality columns. Clicking a row opens the detail panel (method, equation, reference,
  uncertainty basis, assumptions, warnings, nested calculation trace). Measured blend values and interaction
  coefficients are available through the API; their UI forms are planned.
* **Status is never colour alone.** Badges combine an icon, a label and a colour: ✓ pass/calculated/high,
  ! marginal/medium, ▲ low/missing, ✕ fail/unreliable, • neutral.
* **Charts**: 2 px lines, a validated categorical palette (light and dark), a legend for two or more series,
  measured data solid and extrapolated or converted tails dashed in the same colour, a crosshair tooltip with
  keyboard support (← →), and a **Table view** for every chart.
* **Units**: values arrive in canonical units and are displayed in the user's preferred unit per dimension
  (Settings). Missing values still show the column's unit.
* **Warnings**: each result lists its own issues. The latest calculation's issues also go to the global
  Warnings & errors drawer (top right), with a count of warnings and errors.
* **Responsiveness**: two-column layouts collapse to one column below 1100 px. Wide diagrams scroll horizontally
  instead of shrinking text.
* **Accessibility**: skip link, landmarks, `aria-selected` tabs, labelled inputs, focusable charts, and
  `role="alert"` for errors.
* **Themes**: light, dark, or follow the system. Dark mode uses its own palette steps, not an inversion.

## 2. Screens

### 2.1 Dashboard

```
┌ Project ─────────────────────────┐ ┌ Overview ─────────────────────────────┐
│ Current project [select ▾]       │ │ [Materials 15] [Scenarios 5] [Calcs 8]│
│ [new name] [Create project]      │ │ engine · properties · rules · ...     │
│ [Load sample data] [Export] [Import]│└───────────────────────────────────────┘
│ ⚠ Sample data are ILLUSTRATIVE   │
└──────────────────────────────────┘
┌ Recent calculations: when · kind · status · duration · input hash ──────────┐
┌ Workflow: 1 materials → 2 assays/cuts → 3 blend/optimise → 4 reactions →    │
│           5 refinery balance → 6 audit & reproduce                          │
```

![Dashboard](images/01_dashboard.png)

### 2.2 Material catalog

```
┌ Material catalog          [+ New material] [Add pure compound] [Import] [Export selection/all] ┐
┌ Filters ─────────────┐┌ 193 materials ──────────────────────────────┐┌ Kerosene (generic) ─── ✕ ┐
│ [search name/CAS/…]  ││ ☐ Material (formula · CAS · id) │ Category │ ││ built-in · ! generic     │
│ Category  ☐ … (n)    ││   Phase │ Density │ Sulfur │ MW │ ▮▮▮▯ 75 %  │ ││ template · read-only     │
│ Phase     ☐ … (n)    ││   Completeness │ Source                      │ ││ [Select] [Add to project]│
│ Product type ☐ … (n) ││ rows: click = details, ☐ = select           │ ││ [Duplicate] ([Edit]      │
│ Family, Source       ││ sortable headers · paging                   │ ││ [Delete] if editable)    │
│ Refinery section [▾] │└─────────────────────────────────────────────┘│ identification, notes    │
│ Property range       │                                               │ Completeness meter +     │
│  [prop ▾][min][max]  │                                               │ required/recommended     │
│  [unit ▾] ☐ has value│                                               │ [Estimate missing]       │
│ ☐ complete only      │                                               │ [Pseudo-components n=8]  │
│ ☐ hide templates     │                                               │ Properties: value · unit │
└──────────────────────┘                                               │ quality · confidence · ± │
┌ 6 selected  [Blend selected] [Add to project] [Clear] ───────────────┴──────────────────────────┐
│ (Kerosene ✕) (Asphalt 50/70 ✕) (Diesel ✕) (LPG ✕) (Hydrogen gas ✕) (My gas oil ▲ incomplete ✕) │
│ hint: gas + liquid selected → use wt%, mol% or mass amounts                                     │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

* **New material / Edit** opens a form (react-hook-form + zod): identification (id, name, category, phase,
  product type, family, CAS with check digit, formula, synonyms), refinery sections, notes, references; a
  property table (value may be left blank = unknown; unit list restricted to the property's dimension; quality,
  confidence, uncertainty, source); a composition built from any catalog entries on a wt%/vol%/mol% basis with
  "calculate properties from the composition"; distillation curves; and a live completeness meter with a button
  that adds rows for the missing required/recommended properties.
* **Add pure compound** searches the compound database by name, synonym, CAS or formula and adds the compound
  (or its liquefied form) with source-labelled properties.
* **Import** parses the file in the browser first and shows the layout, materials found and every row-level
  problem (wrong unit dimension, unknown property, non-numeric value, invalid quality/confidence, composition
  basis); import is disabled while errors remain.
* **Blend selected** opens the blend calculator with one line per selected entry (equal wt% split).

![Material catalog](images/11_catalog.png)

### 2.2b Project materials

```
┌ Materials [search name/id/category] [New] [Import…]            ┐┌ Editor ──────────────────────────┐
│ list: name · id · category · version · curve flag              ││ id · name · category · phase ·   │
│                                                                ││ role · tags · description        │
│                                                                ││ Properties table: property ·     │
│                                                                ││ value · unit · @T · ± u (1σ) ·   │
│                                                                ││ quality · source/method  [+ add] │
│                                                                ││ Distillation curves (type, basis,│
│                                                                ││ points) · Property curves        │
│                                                                ││ [Save] [Delete] · version history│
└────────────────────────────────────────────────────────────────┘└──────────────────────────────────┘
```

### 2.3 Blend calculator

```
┌ Recipe ──────────────────────────────── [Run] [Save scenario] [Run & save as material] ┐
│ Scenario [▾]  Blend name [...]  Blend id [...]  Specification [▾]                      │
│ Component [▾ material] or 📚 catalog entry   Amount [80]   Unit [vol% ▾]  ✕            │
│ ...                                             Σ = 100                                │
│ [Add project material]  [🔍 Add any material from the catalog…] [Add catalog selection]│
│ ┌ Check before blending (preflight) ─────────────────────────────────────────────────┐ │
│ │ errors (block) · warnings · component completeness · property coverage             │ │
│ │ [Acknowledge warnings and run] [Cancel]                                            │ │
│ └────────────────────────────────────────────────────────────────────────────────────┘ │
│                   ▸ Calculation options (uncertainty: none/linear/Monte Carlo,         │
│                     missing data: range/skip, D86↔TBP method, shrinkage, normalise,    │
│                     blending-rule overrides per property)                              │
└────────────────────────────────────────────────────────────────────────────────────────┘
┌ Blended properties ──────────────────────────────────── [CSV] [XLSX] [JSON] [PDF] ──────┐
│ Specification: [! marginal] EN 590 (selected limits)                                   │
│ [Properties] [Specification] [Distillation] [Composition] [Compare scenarios] [Issues] │
│ results table + detail panel (see shell)                                               │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

![Blend calculator](images/02_blend.png)

Before every run the recipe is checked (`POST /catalog/preflight`). Blocking errors (for example vol% of a gas
with liquids) are shown and the blend is not run; warnings (incomplete or estimated components, properties missing
for some components, mixed phases) must be acknowledged once per recipe.

![Blend preflight](images/12_blend_preflight.png)

### 2.4 Blend optimiser

Components with cost and availability bounds, constraints (spec set and/or custom limits), basis and total amount.
Results show status, amounts and fractions, cost, a constraint table (LP value, verified value, binding, shadow
price, relaxation needed), the verification blend and warnings for constraints that are checked only afterwards.

### 2.5 Distillation and assays

```
[Assay cuts & yields] [Curve tools (convert / interpolate)]
┌ Assay: material [▾]  cut scheme [full_range ▾ | custom]  [Run] ┐
┌ Cut yields (vol%, wt%) bars ┐ ┌ TBP curve: measured solid, extrapolated dashed, cut markers ┐
┌ Cut yields and properties (cuts as columns; yield ± u; corr. tags) · assay closure · issues ┐
│ [Save cuts to material library]                                                              │
```

![Cuts](images/05_cuts.png)

### 2.6 Reactions

Equation editor with a library picker (27 reactions), **Analyse** (species with formula, MW and Cp range, balance
residuals, and a ΔH°/ΔG°/ln K vs T table) and **Balance** (reactants → products). The reactor panel has tabs for
equilibrium, conversion (stoichiometric) and the lumped hydrotreater. Each shows outlet flows, conversion and
selectivity, ln K vs ln Q at the outlet, the duty, and balance checks. The kinetic PFR/batch reactor is available
through the API (`/calc/reactions/kinetic`); its UI form is planned.

### 2.7 Thermodynamics

Mixture state (components, mole fractions, T, p, EOS PR/SRK). Results: the stability test outcome, phase
split, liquid and vapour compositions (x, y), the feed's Z roots, the stable Z and density, and pure-component vapour
pressure. Binary interaction parameters k_ij can be passed through the API; bubble- and dew-point pressures exist
in the engine (`apb.thermo.flash`), and their endpoint and form are planned.

### 2.8 Refinery balance

```
┌ Network: tolerance [0.5 %]  default meter σ [1 %]            [Balance & reconcile] ┐
│ Material flow diagram (columns by depth; width ∝ √flow; dashed = unmeasured;       │
│ node status ✓ closed / ! open / ? incomplete) [Table view]                         │
│ [Balance results] [Streams] [Nodes]                                                 │
│ Receipts · Dispatch+fuel+flare+losses · Inventory change · Unaccounted              │
│ Node balances · Element balances · Reconciliation (χ² test, adjustments, |z|, flags)│
```

![Refinery balance](images/06_refinery.png)

### 2.9 History and audit

A calculation list (kind, status, time, duration, hash, actor) with detail: stored input, result, and **Re-run** →
"reproduced exactly" or a list of differing paths. The audit log shows time, actor, action, entity and details.

### 2.10 Settings and Help

Settings: display unit per dimension, theme, language, and actor name. Help: how to read results (quality,
confidence, ± U, status), key methods, and a searchable catalogue of properties and rules.

### 2.11 Dark theme

![Dark theme, blended crude TBP with extrapolated tail dashed](images/11_dark.png)

## 3. Planned UI work (P2+)

Drag-and-drop flowsheet editor for networks, multi-scenario dashboards with deltas, assay library browser,
inline editing of property curves with a plot, a PDF report generator (Phase 1 uses print-to-PDF), and
additional languages (the string catalogue is in `frontend/src/i18n`).
