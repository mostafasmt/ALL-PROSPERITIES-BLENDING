# APB - All-Properties Blending Workbench

A browser-based engineering application for **materials, refinery streams and crude assays**: pick any materials
from an extensible catalog (or define your own), blend them on mass, volume or mole basis with recognised
non-linear rules, check specifications with uncertainty, optimise cost, work with distillation curves and cuts,
simulate reactions, and close and reconcile refinery mass balances.
Every result carries its **value, unit, method, reference, data quality, confidence, uncertainty, assumptions,
warnings and full calculation trace**, and every calculation can be re-run and verified.

> **Sample data are illustrative, not measured.** Do not use them for design or product release.

| | |
|---|---|
| Engine | Python 3.11+ library `apb` (NumPy/SciPy/pandas; `chemicals` + `thermo` for compound data), independent of the web layer |
| Catalog | 193 built-in materials (compounds, petroleum products and streams, gases, mixtures, utilities, chemicals, catalysts, additives, samples) + ~70 000 compounds on demand + custom, imported and plugin materials - see [docs/11](docs/11_material_catalog.md) |
| Server | FastAPI + SQLAlchemy 2 (SQLite by default, PostgreSQL-ready) with Alembic migrations, OpenAPI at `/api/docs` |
| UI | React 18 + TypeScript (Vite), React Router, TanStack Query/Table, zustand, react-hook-form + zod, light/dark themes, display-unit preferences |
| Tests | 439 backend tests (94 % branch coverage, 100 % on input validation) and 70 frontend tests |
| Validation | 40 checks against CoolProp, NIST-JANAF, NBS tables and Poling et al., see [docs/08](docs/08_validation_report.md) |

## Quick start

Requirements: Python ≥ 3.11 and Node.js ≥ 20.19 (Vite 8).

```bash
# 1. Backend
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                                  # add ,reference for the benchmark tests
uvicorn apb_server.main:app --reload --port 8000         # API on http://127.0.0.1:8000/api/docs

# 2. Frontend (second terminal)
cd frontend
npm install
npm run dev                                              # UI on http://localhost:5173 (proxies /api)
```

On start the server upgrades the database schema (Alembic), loads the material catalog (built-in packs, plugins,
`APB_CATALOG_PATH` packs) and mirrors it into the database. On first start it also creates a **Demo refinery**
project with the illustrative sample materials, recipes and network (`APB_SEED_DEMO_PROJECT=false` disables this).

### Dependencies

`pip install -e ".[dev]"` installs everything the application needs:

| Purpose | Backend packages |
|---|---|
| Numerics, optimisation, tables | numpy, scipy, pandas, openpyxl |
| Compound data (identifiers, constants, T-dependent properties with method provenance) | chemicals, thermo |
| Web API, validation, uploads | fastapi, uvicorn, pydantic, pydantic-settings, python-multipart |
| Persistence and migrations | sqlalchemy, alembic |
| Tests and tooling (`dev`) | pytest, pytest-cov, hypothesis, httpx, ruff, mypy |
| Independent reference for benchmarks (`reference`, optional) | CoolProp |

Frontend (`npm install`): react, react-dom, react-router, @tanstack/react-query, @tanstack/react-table, zustand,
react-hook-form, zod, @hookform/resolvers, papaparse, read-excel-file, lucide-react; dev: vite, vitest,
@testing-library/*, typescript.

### Single-server mode

```bash
cd frontend && npm run build
cd ../backend && APB_STATIC_DIR=../frontend/dist uvicorn apb_server.main:app --port 8000
# UI and API on http://127.0.0.1:8000
```

### Configuration

Environment variables (or `backend/.env`), prefix `APB_`:

| Variable | Default | Meaning |
|---|---|---|
| `APB_DATABASE_URL` | `sqlite:///./apb.db` | Any SQLAlchemy URL (for example PostgreSQL) |
| `APB_STATIC_DIR` | unset | Serve the built UI from this directory |
| `APB_CORS_ORIGINS` | `["http://localhost:5173", "http://127.0.0.1:5173"]` | Allowed origins for the dev UI |
| `APB_MAX_UPLOAD_MB` | `20` | Import size limit |
| `APB_SEED_DEMO_PROJECT` | `true` | Create the demo project on first start |
| `APB_LOG_LEVEL` / `APB_LOG_JSON` | `INFO` / `true` | Logging |
| `APB_RECORD_HISTORY` | `true` | Store every calculation for history and re-run |
| `APB_CATALOG_PATH` | unset | Directories (`os.pathsep`-separated) of JSON catalog packs to load, e.g. `examples/catalog_packs` |
| `APB_PLUGINS` | unset | Comma-separated Python modules exposing `register(api)` (installed packages can use the `apb.plugins` entry point instead) |

For PostgreSQL: `pip install "psycopg[binary]"`, set `APB_DATABASE_URL=postgresql+psycopg://user:pass@host/db` and
start the server (it migrates automatically), or run `cd backend && alembic upgrade head`.

Phase 1 has **no authentication**. Run it on a trusted network only (see [docs/09](docs/09_assumptions_limitations.md)).

## Material catalog

Open **Material catalog** in the UI to search by name, synonym, CAS or formula, filter by category, phase,
product type, chemical family, source, refinery section or a property range, and select any number of materials
of any kind (for example kerosene + asphalt + hydrogen + a custom stream). From the selection tray: **Blend
selected** or **Add to project**. **New material** defines a custom compound, mixture (by composition of other
catalog entries) or stream - unknown properties can be left blank and estimated later; **Add pure compound**
pulls any compound from the compound database; **Import** previews a CSV/XLSX/JSON file row by row before
uploading. Each entry shows a completeness indicator (known / correlated / estimated / unreliable / missing), and
the blend calculator runs a preflight that must be acknowledged when components are incomplete. Details, sources
and the plugin API: [docs/11_material_catalog.md](docs/11_material_catalog.md).

```python
from apb.plugins import build_environment
from apb.blending.engine import BlendComponent

env = build_environment()                      # built-in packs + plugins + APB_CATALOG_PATH packs
mats = [env.catalog.get(i).material for i in ("kerosene_generic", "asphalt_50_70", "hydrogen")]
res = env.engine.blend([BlendComponent(m, a, "wt%") for m, a in zip(mats, (60, 35, 5))])
print(res.get("sulfur").value, res.get("sulfur").confidence.label)
```

## Using the engine directly

```python
from apb.properties import default_registry
from apb.samples import load_samples
from apb.blending.engine import BlendEngine, BlendComponent
from apb.blending.specs import BUILTIN_SPECS, check_specification

reg = default_registry()
s = load_samples(reg)
result = BlendEngine(reg).blend([BlendComponent(s.materials["ulsd"], 80, "vol%"),
                                 BlendComponent(s.materials["kerosene"], 20, "vol%")])
visc = result.get("kinematic_viscosity", 313.15)
print(visc.value, visc.unit, visc.quality.value, visc.confidence.label, visc.uncertainty.expanded, visc.rule_name)
print(check_specification(result, BUILTIN_SPECS["en590_diesel"]).status)
```

## Tests and validation

```bash
cd backend
pytest                                   # all backend suites
pytest --cov=apb --cov=apb_server --cov-branch
pytest -m benchmark                      # needs:  pip install -e ".[dev,reference]"
APB_UPDATE_GOLDEN=1 pytest tests/golden  # regenerate golden files after a reviewed change
ruff check src tests scripts
python scripts/validation_report.py --with-tests   # regenerates docs/08_validation_report.md

cd ../frontend
npm test                                 # vitest
npm run typecheck
```

## Importing data

The material library accepts CSV (long or wide layout), XLSX (`materials` and `distillation` sheets) and JSON.
Ready-made examples are in [`examples/`](examples):

* `materials_long.csv`: one row per measured value, with unit, quality, uncertainty, temperature, source and method
* `materials_wide.csv`: one row per material, with columns such as `kinematic_viscosity@40C [cSt]`
* `crude_assay.json`: a crude with a TBP curve and a sulfur distribution curve (for cut analysis)
* `catalog_import.csv`: catalog import with catalog metadata (product type, synonyms, sections), full provenance
  columns and a mixture defined by composition rows (`component` column)
* `catalog_packs/site_crudes.json`: a data pack for `APB_CATALOG_PATH`

## Repository layout

```
backend/
  src/apb/            engine: core, properties, models, catalog, blending, distillation, correlations,
                      uncertainty, thermo, reactions, refinery, io, plugins, data (incl. catalog/*.json)
  src/apb_server/     FastAPI app: routers, services, persistence, migrations (Alembic), schemas
  scripts/            build_catalog.py (+ catalog_sources/), build_component_db.py, build_samples.py,
                      validation_report.py
  tests/              unit, property_based, golden, benchmark, integration, api
frontend/
  src/                api, components, pages, state, lib, i18n (+ *.test.ts[x])
docs/                 specification, methodology, architecture, data model, API, UI, validation,
                      assumptions & limitations, roadmap
examples/             import files
```

## Documentation

1. [Executive summary](docs/01_executive_summary.md)
2. [Functional specification](docs/02_functional_specification.md)
3. [Scientific methodology](docs/03_scientific_methodology.md)
4. [Architecture](docs/04_architecture.md)
5. [Data model](docs/05_data_model.md)
6. [API specification](docs/06_api_specification.md)
7. [UI wireframes](docs/07_ui_wireframes.md)
8. [Validation report](docs/08_validation_report.md)
9. [Assumptions and limitations](docs/09_assumptions_limitations.md)
10. [Roadmap](docs/10_roadmap.md)
11. [Material catalog](docs/11_material_catalog.md)
