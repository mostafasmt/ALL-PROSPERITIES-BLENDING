# 06 - API specification

* Base path: `/api/v1`. The interactive OpenAPI documentation is at `/api/docs` (Swagger UI) and `/api/redoc`,
  and the machine-readable schema is at `/api/openapi.json`. The OpenAPI schema is authoritative for field-level
  detail.
* JSON in and out. Request bodies are validated strictly: unknown fields are rejected in calculation requests
  (material documents ignore read-only fields echoed from earlier responses), and sizes and ranges are bounded. Values are sent in any accepted unit and returned in **canonical units**.
* Optional header `X-APB-User: <name>` records the actor in the history and audit log. There is no
  authentication in Phase 1.
* Every response carries `X-Request-ID`.

## 1. Error envelope

All errors use one shape. HTTP 422 is returned for validation and engineering errors, 404 for not found, and 500
for unexpected failures (a generic message with the request id; details go only to the server log).

```json
{"error": {"code": "MATERIAL.NO_PROJECT", "message": "material reference 'nope' requires a project_id", "context": {}}}
```

Codes are namespaced (`REQUEST.INVALID`, `UNIT.*`, `RULE.DOMAIN`, `CUTS.NO_CURVE`, `REACTION.CANNOT_BALANCE`,
`NETWORK.INVALID`, `IMPORT.FILE_TYPE`, ...). For `REQUEST.INVALID`, `details` lists `{loc, msg, type}` per field.

## 2. Calculation envelope

Every `/calc/*` endpoint stores the calculation (unless history is disabled) and returns:

```json
{
  "calculation_id": "06f2c0b49c3f426e92571d6f414de227",
  "kind": "blend",
  "input_hash": "e5ad6fdb470e2406ee1bbb9511c3c46533ef258668bfb413ee490efdd1f6f736",
  "engine_version": "0.1.0",
  "duration_ms": 21.8,
  "result": { "...": "kind-specific, see below" }
}
```

## 3. Endpoints

### Reference data

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness and engine version |
| GET | `/meta` | Engine version and sizes (properties, rules, components, specifications, reactions, catalog materials, estimators) and loaded plugins |
| GET | `/properties` | Property catalogue (definition, units, rules, limits, standards, caveats) |
| GET | `/units` | Conversion table per dimension (`unit`, `factor`, `offset` to the reference unit) |
| POST | `/units/convert` | `{value, from_unit, to_unit, difference}` → converted value (offset ignored for differences) |
| GET | `/rules` | Blending rules (id, name, kind, basis, equation, reference, confidence) |
| GET | `/specs` | Built-in specification sets (illustrative subsets) |
| GET | `/components`, `/components/{id}` | Pure-component database |
| GET | `/reactions/library` | Refinery reaction library (27 reactions) |
| GET | `/cut-presets` | Cut schemes (`atmospheric`, `full_range`) |
| GET | `/samples` | Illustrative sample materials, recipes and network |

### Material catalog

See [11_material_catalog.md](11_material_catalog.md). Built-in, sample and plugin entries are read-only
(`CATALOG.READ_ONLY`); duplicate them to edit.

| Method | Path | Description |
|---|---|---|
| GET | `/catalog/materials` | Search. `q` (name, synonym, CAS, formula, tag, product type, section); repeatable filters `category`, `phase`, `product_type`, `family`, `origin`; `section`, `tag`, `has_property`; range `prop` + `prop_min`/`prop_max` + `prop_unit` (converted; wrong dimension → `UNIT.MISMATCH`); `ready`, `template`; `sort` (`relevance`, `name`, `category`, `origin`, `completeness`, `updated`, `-` for descending); `limit` ≤ 500, `offset` → `{total, items[], facets{}}` |
| POST | `/catalog/materials` | Create a custom material (catalog document; only id, name, category, phase required; `compute_from_composition`) |
| GET, PUT, DELETE | `/catalog/materials/{id}` | Detail (document, completeness report, issues) / update / delete |
| POST | `/catalog/materials/{id}/duplicate` | Editable copy `{id?, name?}` |
| POST | `/catalog/materials/{id}/estimate` | `{apply, targets?}` → estimates (method, reference, uncertainty, inputs); `apply` stores them |
| POST | `/catalog/materials/{id}/compute` | Recalculate a mixture from its composition |
| GET | `/catalog/materials/{id}/completeness` | Completeness report |
| POST | `/catalog/completeness` | Completeness of an unsaved document `{material, product_type?}` |
| POST | `/catalog/preflight` | `{project_id?, components[{catalog_id \| material_id \| material, amount, unit}], properties?, normalize}` → `{ok, requires_acknowledgement, errors[], warnings[], components[], fractions, coverage[]}` |
| POST | `/catalog/import` | Multipart `.csv`, `.xlsx`, `.json` → `{created[], updated[], rejected[{id, error}], issues[]}` |
| GET | `/catalog/export?format=json\|csv\|xlsx&ids=a,b` | Catalog pack (JSON) or property table (CSV/XLSX) |
| GET | `/catalog/compounds/search?q=` | Compound database search (name, synonym, CAS, formula) |
| POST | `/catalog/compounds` | Add a compound `{identifier, liquefied?, id?, name?}` (an existing built-in entry is returned instead of a duplicate) |
| POST | `/catalog/pseudo-components` | `{catalog_id \| material_id \| material, n \| cut_points_c, save, prefix}` → pseudo-components (saved with origin `assay`) |
| GET | `/catalog/taxonomy` | Categories, phases, origins, product types, refinery sections, families, completeness profiles, estimators |
| GET | `/catalog/packs` | Loaded packs and plugins, load issues, entry counts by origin |

### Projects, materials and scenarios

| Method | Path | Description |
|---|---|---|
| GET, POST | `/projects` | List / create (`{name, description, settings}`) |
| POST | `/projects/import` | Import a project export (JSON) |
| GET, PUT, DELETE | `/projects/{pid}` | Read / update / delete (cascades to materials and scenarios) |
| GET | `/projects/{pid}/export` | Full project as JSON (materials with version history, scenarios) |
| POST | `/projects/{pid}/load-samples` | Load the illustrative sample materials and scenarios |
| GET, POST | `/projects/{pid}/materials` | List / create a material (material document, see data model §1.3) |
| POST | `/projects/{pid}/materials/import` | Multipart upload of `.csv`, `.xlsx` or `.json` → `{created, updated, issues}` |
| GET, PUT, DELETE | `/projects/{pid}/materials/{key}` | Read / update (`?note=` stored with the version) / delete |
| GET | `/projects/{pid}/materials/{key}/versions` | Version history (document, actor, note, time) |
| POST | `/projects/{pid}/materials/from-catalog` | `{catalog_ids[], replace}` → copy catalog entries into the project `{added[], updated[]}` (`MATERIAL.EXISTS` unless `replace`) |
| POST | `/projects/{pid}/materials/{key}/publish` | `{catalog_id?, product_type?}` → publish a project material as a user catalog entry |
| GET, POST | `/projects/{pid}/scenarios` | List / create `{name, kind, input}` |
| PUT, DELETE | `/projects/{pid}/scenarios/{sid}` | Update / delete |

### Calculations

| Method | Path | Body (main fields) | Result |
|---|---|---|---|
| POST | `/calc/blend` | `project_id?`, `recipe{id, name, components[{material_id \| catalog_id \| material \| recipe, amount, unit}]}`, `options`, `spec_id?` or `spec?`, `save_as_material` | `blend` (BlendResult), `material` (blend as a material document), `spec_report?`, `saved_material?` |
| POST | `/calc/optimize` | `components[{material_id \| catalog_id \| material, cost, min_amount, max_amount}]`, `constraints[]` and/or `spec_id`, `basis`, `total_amount` | `status`, `amounts`, `fractions`, `cost`, `constraints[]` (LP and verified values, satisfied, binding, shadow price, relaxation needed when infeasible), `verification` (full engine blend), `issues`, `message` |
| POST | `/calc/distillation/convert` | `curve`, `target` (`TBP` \| `D86`), `method` | converted curve, issues |
| POST | `/calc/distillation/interpolate` | `curve`, `percents[]`, `reconcile`, `smooth` | points with extrapolated flags, reconciliation adjustments, fit |
| POST | `/calc/distillation/cuts` | `material_id`, `catalog_id` or `material`, `cuts[{name, start_c, end_c}]` or `preset`, `step_k`, `d86_method` | cuts (yields ± u, properties, pseudo-component, open-end flags), completed TBP, closure, characterisation, `cut_materials` |
| POST | `/calc/thermo/eos` | state (`components`, `composition`, `temperature`, `pressure`, `model`, `kij`) | `z_roots`, `z_stable`, `phi` (fugacity coefficients), `density_kg_m3`, `molar_volume_m3_mol`, `enthalpy_departure_J_mol` |
| POST | `/calc/thermo/flash` | state | `phase` (two-phase, liquid or vapor after the stability test), `beta` (vapour fraction), `x`, `y`, `k`, `z_liquid`, `z_vapor`, convergence, issues |
| POST | `/calc/thermo/psat` | `component`, `temperature`, `model` | vapour pressure |
| POST | `/calc/reactions/parse` | `equation`, `temperatures_k[]` | species, balance residuals, ΔH/ΔS/ΔG/K vs T, completeness |
| POST | `/calc/reactions/balance` | `reactants[]`, `products[]`, `reversible` | balanced equation, coefficients |
| POST | `/calc/reactions/conversion` | `inlet{species: kmol/h}`, `reactions[{equation, conversion \| extent, key_species}]`, `mode`, `t_in_k`, `t_out_k` | outlet, conversions, selectivities, yields, duty, element/charge/mass/energy balances |
| POST | `/calc/reactions/equilibrium` | `inlet`, `equations[]`, `temperature_k`, `pressure_kpa`, `k_override?` | equilibrium outlet, extents, K, balances |
| POST | `/calc/reactions/kinetic` | `inlet`, `laws[{equation, a, ea_kj_mol, orders, reversible}]`, `reactor`, `temperature_k`, `pressure_kpa`, `residence_time_h`, `deactivation`, `kd`, `time_on_stream_h` | profiles, outlet, conversion, balances |
| POST | `/calc/reactions/hds` | feed flow, sulfur, nitrogen, density, LHSV, temperature, kinetics (k0, Ea, order, activity, H2 terms) | product S/N, conversions, H2 consumption (kg/h, Nm³/m³, scf/bbl), H2S/NH3, balances, heat |
| POST | `/calc/balance` | `network{nodes[], streams[]}`, `reconcile`, `tolerance_pct`, `default_rel_std`, `alpha` | closure (overall, by role, nodes, elements), reconciliation (variables, global test, closure after) |

### History, audit and export

| Method | Path | Description |
|---|---|---|
| GET | `/calculations?project_id=&kind=&limit=` | Calculation summaries, newest first (limit ≤ 500) |
| GET | `/calculations/{id}` | Stored input, result, hash, engine version, actor, duration |
| POST | `/calculations/{id}/rerun` | Re-executes the stored input → `{reproducible, input_hash_verified, differences[], difference_count, engine_version_original, engine_version_now}` |
| GET | `/audit?project_id=&limit=` | Append-only audit events, newest first (limit ≤ 1000) |
| POST | `/export` | `{format: xlsx \| csv, filename, sheets{name: {columns, rows}}}` → XLSX file or ZIP of CSVs (formula-injection safe) |

## 4. Example: blend with specification check

Request:

```http
POST /api/v1/calc/blend
Content-Type: application/json
X-APB-User: j.doe

{
  "project_id": "f857389e11834324b0c40faafb0700d6",
  "recipe": {"id": "b1", "name": "Diesel pool",
             "components": [{"material_id": "ulsd", "amount": 80, "unit": "vol%"},
                            {"material_id": "kerosene", "amount": 20, "unit": "vol%"}]},
  "options": {"properties": ["density", "flash_point"], "uncertainty": "linear"},
  "spec_id": "en590_diesel"
}
```

Response (abridged):

```json
{
  "calculation_id": "06f2c0b4...", "kind": "blend", "input_hash": "e5ad6fdb...", "engine_version": "0.1.0",
  "result": {
    "blend": {
      "fractions": {"volume": [0.8, 0.2], "mass": [0.8068, 0.1932], "mole": ["..."]},
      "properties": [
        {"key": "density@288.15K", "value": 828.0, "unit": "kg/m3", "status": "calculated", "confidence": "low",
         "uncertainty": {"expanded": 1.85, "lower_bound": true, "basis": "..."}, "trace": {"...": "..."}},
        {"key": "flash_point", "value": 331.58, "unit": "K", "rule_id": "wickey_chittenden", "status": "calculated",
         "uncertainty": {"expanded": 6.0, "...": "..."}}
      ],
      "issues": [ ]
    },
    "material": {"id": "b1", "properties": ["..."]},
    "spec_report": {"spec_id": "en590_diesel", "status": "unknown",
                    "checks": [{"property_id": "density", "status": "pass"},
                               {"property_id": "flash_point", "status": "marginal",
                                "message": "within limits but the ±6 (k=2) uncertainty band crosses a limit - confirm by measurement"},
                               {"property_id": "sulfur", "status": "unknown", "message": "no value"}]}
  }
}
```

In this example the overall verdict is `unknown` because properties that the spec requires were not requested.
The engine does not report `pass` for a spec it could not fully check.

## 5. Example: re-run

```http
POST /api/v1/calculations/06f2c0b49c3f426e92571d6f414de227/rerun
```

```json
{"calculation_id": "06f2c0b49c3f426e92571d6f414de227", "kind": "blend",
 "input_hash": "e5ad6fdb470e2406ee1bbb9511c3c46533ef258668bfb413ee490efdd1f6f736", "input_hash_verified": true,
 "engine_version_original": "0.1.0", "engine_version_now": "0.1.0",
 "reproducible": true, "differences": [], "difference_count": 0}
```

`input_hash_verified` confirms that the stored input has not changed since it was recorded. `differences` lists
the JSON paths whose values differ between the stored and the new result.

## 6. Limits

| Limit | Default | Setting |
|---|---|---|
| Upload size | 20 MB | `APB_MAX_UPLOAD_MB` |
| Import rows | 100 000 | code constant |
| Components per blend / optimisation | 100 | schema |
| Curve points | 500 | schema |
| Network | 500 nodes, 2000 streams | schema |
| Monte Carlo samples | 100-20 000 | schema |
| Blend nesting depth | 10 | engine |

## 7. Versioning

The path version (`/v1`) changes only on breaking API changes. `engine_version` in every result identifies the
calculation code. A change in engine version is also visible through re-runs of stored calculations.
