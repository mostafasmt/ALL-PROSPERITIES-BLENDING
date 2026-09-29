# 11 - Material catalog

The material catalog is the application-wide library of everything that can be blended, characterised or
reacted. It is not a fixed list: it is assembled at start-up from data packs, a compound database and plugins,
and users add to it through the browser (custom materials, imports, compounds, pseudo-components). Any number of
entries of any kind can be selected together - for example a kerosene, an asphalt, hydrogen, a custom stream and
an assay pseudo-component in one blend.

## 1. What is in it

| Source | Origin label | Content (built-in release) | Editable |
|---|---|---|---|
| Pure compounds | `builtin` | 111 refinery-relevant compounds (C1-C20 paraffins, iso-paraffins, naphthenes, olefins, aromatics and polyaromatics, light gases, H2, H2S, CO2, N2, sulfur species, oxygenates, alcohols, glycols, amines, acids, solvents, water, sulfur, NaCl, NaOH ...), with liquefied variants of light gases | no (duplicate) |
| Petroleum templates | `builtin` | 36 generic products and streams: 5 crude oils/condensate, naphthas, gasoline, reformate, alkylate, isomerate, FCC gasoline, kerosene, Jet A-1, diesel, gas oils, LCO, fuel oils, VGO, atmospheric and vacuum residue, slurry oil, 2 asphalt grades, 2 petroleum cokes, 5 lube base oils, 2 waxes, white spirit | no (duplicate) |
| Gases and mixtures | `builtin` | 12 composition-defined mixtures: LPG, commercial propane/butane, mixed butylenes, mixed xylenes, sweet/sour/acid gas, natural gas, refinery fuel gas, flare gas, H2-rich off-gas | no (duplicate) |
| Utilities and chemicals | `builtin` | 7: produced, process, sour and boiler-feed water, 50 % caustic, 50 % MDEA, 98 % sulfuric acid | no (duplicate) |
| Catalysts and additives | `builtin` | 12: CoMo/NiMo hydrotreating, FCC equilibrium, reforming Pt-Re, Claus alumina catalysts; pour-point depressant, corrosion inhibitor, static dissipator, lubricity improver, drag reducer, demulsifier, antifoam | no (duplicate) |
| Samples | `sample` | the 15 illustrative assay/blendstock samples of the demo project | no (duplicate) |
| Compound database | `compound_db` | any of ~70 000 compounds in the `chemicals` database, added on demand | yes |
| Plugins and data packs | `plugin` | whatever installed plugins or `APB_CATALOG_PATH` packs provide | no (duplicate) |
| Users | `user`, `import`, `assay` | custom materials, imported files, generated pseudo-components | yes |

Taxonomy (all extensible): 18 material categories, 5 phases, 60 product types, 26 refinery sections/units and
20 chemical families (`GET /api/v1/catalog/taxonomy`).

## 2. Provenance rules

Every value in the catalog is a normal APB property value: value, unit (entered and canonical), quality,
confidence, standard uncertainty, source (kind, reference, method, detail) and conditions.

* **Pure compounds** are built by `scripts/build_catalog.py` from the `chemicals` (constants) and `thermo`
  (temperature-dependent properties) libraries; the library versions are recorded in each pack header.
  Constants use explicit data-source preference lists (no estimation methods) - for example CRC first for
  melting points, IEC/NFPA data only for flammability limits. Temperature-dependent values are taken only inside
  each method's validity range; predictive methods are allowed only for C/H compounds. Molecular weight and
  heating values are `calculated` from the formula; data-table values are `reference`.
* **Templates** describe a product *type*, not a batch. Each value is a typical value with its typical range;
  quality `estimated`, confidence `low`, standard uncertainty = (range width)/4 (the range is about ±2σ).
  Properties a template does not state (molecular weight, heating values, Watson K, critical constants) are
  estimated at build time from the template's own values with the correlation registry and labelled
  `estimated`/`low` with at least 3 % uncertainty and the note "estimated from the template's typical values".
* **Mixtures** defined by a composition (catalog ids on a mass, volume or mole basis) get their properties from
  the blend engine at build time (or when a user saves the mixture); each value carries the blend rule as its
  method.
* **Imported** values keep the quality, confidence, uncertainty (with its unit and basis), source and method
  columns of the file; the source detail records the row number.

Generic templates are labelled in the UI ("generic template") and in every blend result through their
quality and confidence; they must be replaced with measured data before design or product release.

## 3. Completeness

A material is checked against a **profile** of required and recommended properties for its kind (20 profiles:
gasoline, naphtha, kerosene/jet, diesel, fuel oil, VGO, crude, asphalt, petroleum coke, lube base oil, wax, LPG,
gas, water, catalyst, additive, pure liquid, pure gas, pseudo-component, generic). The profile is chosen by
product type, then category/phase. Alternatives count (density *or* SG *or* API; cetane number *or* index).

| Status | Meaning |
|---|---|
| known | measured or reference data |
| correlated | calculated or correlated from other data |
| estimated | estimated, assumed or generic typical value |
| unreliable | a value with confidence "unreliable" |
| missing | required/recommended but absent |

`score` = share of required properties available; `ready` = no required property missing or unreliable. An
incomplete material can still be used: the blend preflight lists what is missing and asks the user to
acknowledge before the blend runs, and the blend result reports the affected properties as ranges or missing.

## 4. Estimating missing properties

`POST /catalog/materials/{id}/estimate` previews (and with `apply` stores) every estimate the correlation
registry can make from the data present. Estimators never replace existing values. Built-in estimators:

| Estimator | Targets | From |
|---|---|---|
| density_relations | density, SG, API | any one of them (ASTM D1250-80) |
| gas_ideal | gas density, relative density | molecular weight (ideal gas) |
| characterisation | Watson K, MW, Tc, Pc, ω, refractive index | boiling point (curve or NBP) + SG (Riazi-Daubert, Kesler-Lee) |
| heating_values | HHV, LHV | C + H (Channiwala-Parikh) or SG (Cragoe) |
| fuel_quality | AKI, sensitivity, C/H, cetane index, flash point | RON+MON, C+H, density + D86 |
| viscosity | kinematic ↔ dynamic viscosity (ASTM D341 temperature relation), Abbott viscosities | density; Kw + API (distillates) |

## 5. Pseudo-components

Any material with a distillation curve (TBP, D2892, D5236, D5177, D86, D1160, D2887, D7169; converted to TBP)
can be split into pseudo-components by equal temperature intervals (`n`) or at given cut points. Each has the
boiling range, yields (vol and wt %), MeABP as normal boiling point, SG, MW, Tc, Pc, ω, Watson K and every
property blended for the cut from the assay's distribution curves - all `correlated`, with the parent recorded.

## 6. Selecting and blending

* Any catalog entry can be used directly in a blend, optimisation or cut analysis with `catalog_id` (no copy
  into the project needed); the calculation record stores the resolved documents, so it stays reproducible.
* `POST /projects/{pid}/materials/from-catalog` copies entries into a project (versioned, tagged
  `catalog:<id>`); `POST /projects/{pid}/materials/{key}/publish` makes a project material a catalog entry.
* **Preflight** (`POST /catalog/preflight`) checks a prospective recipe: blocking errors (for example vol% of a
  gas with liquids - `BLEND.PHASE_BASIS`; mixed wt%/vol% fractions), per-component completeness, and per-property
  coverage (complete, missing for some components, missing for all, not applicable to the phase mix).
  `requires_acknowledgement` makes the UI ask the user to confirm the warnings before running.
* Properties whose blending rule does not apply to the phases present (viscosity, flash point, density of a
  gas + liquid mix, ...) are reported as *not applicable*, never computed.

## 7. Import

CSV/XLSX in **long** layout (one row per value):

```
material_id,material_name,category,phase,product_type,property,value,unit,temperature,quality,confidence,uncertainty,source
kero_t12,Kerosene tank 12,product,liquid,kerosene,density,801.2,kg/m3,15,measured,high,0.3,LIMS 4471
kero_t12,,,,,flash_point,43,degC,,measured,high,1,ASTM D56
```

Optional columns: `uncertainty_unit`, `uncertainty_basis`, `pressure`, `pressure_unit`, `source_kind`, `method`,
and catalog metadata `cas, formula, family, synonyms, refinery_sections, notes, references, description, tags`.
A row with a `component` column is a composition line (`unit` must be wt%, vol% or mol%; one basis per
material). **Wide** layout: one row per material, columns `property [unit]` or `property@40C [unit]`. **JSON**: a
material document, a list, or a catalog pack (as produced by the export). Units are validated against each
property's dimension (a density in °C or a sulfur content in mm²/s is rejected with `UNIT.MISMATCH`); the browser
shows a row-by-row preview before uploading.

## 8. Extending without changing core code

| Mechanism | How |
|---|---|
| Data pack | A JSON file `{"pack": {...}, "defaults": {...}, "materials": [...]}` in a directory listed in `APB_CATALOG_PATH` (`os.pathsep`-separated). Defaults fill quality/confidence/source of every value. Bad entries are rejected individually and reported (`GET /catalog/packs`). |
| Plugin module | `APB_PLUGINS=my_module` (comma-separated); `my_module.register(api)` receives a `PluginAPI`. |
| Installed plugin | An installed distribution exposing an entry point in the group `apb.plugins`. |

`PluginAPI` methods: `add_property`, `add_rule`, `add_estimator`, `add_profile`, `add_term` (product types,
refinery sections, families), `add_catalog_pack`, `add_material`, `add_reaction`. A plugin that raises is
skipped and reported (`PLUGIN.FAILED`); it never prevents start-up. The test
`test_plugins_and_catalog_packs_extend_everything_without_core_changes` demonstrates a plugin that adds a new
property, product type, completeness profile, estimator and material, and a data pack with site crude data.

## 9. Persistence

Read-only entries (built-in, sample, plugin) are mirrored into the database at start-up and replaced when their
content hash changes; user entries are owned by the database.

| Table | Content |
|---|---|
| `catalog_materials` | id, name, category, phase, product type, family, origin, pack, CAS, formula, template and read-only flags, tags, sections, search text, full JSON document, completeness summary and score, content hash, version, audit fields |
| `catalog_property_index` | one row per property value (canonical value, temperature, quality, confidence) for property-range search |

Schema changes are Alembic migrations (`apb_server/migrations`, applied automatically at start-up; for
PostgreSQL run `alembic upgrade head` with `APB_DATABASE_URL` set). Databases created before migrations existed
are stamped at the baseline and upgraded.

## 10. Rebuilding the built-in packs

```bash
cd backend
python scripts/build_catalog.py          # regenerates src/apb/data/catalog/*.json
```

Sources: `scripts/catalog_sources/compounds.py` (curated compound list with overrides) and
`scripts/catalog_sources/templates.py` (templates and mixtures with typical ranges and references). The output
is deterministic for given `chemicals`/`thermo` versions (recorded in each pack header); review the diff after
upgrading those libraries.
