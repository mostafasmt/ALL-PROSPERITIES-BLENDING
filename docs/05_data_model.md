# 05 - Data model

Two layers: the **engine domain model** (Python dataclasses in `apb`, serialised to JSON) and the
**persistence model** (SQLAlchemy tables in `apb_server.db`). Engine objects are stored as JSON documents
inside the relational tables, so the schema stays stable while the domain model evolves, and every stored
document is directly re-usable as engine input.

## 1. Engine domain model

```mermaid
classDiagram
    class Material {
      id, name, category, phase, stream_role
      component_id?, description, tags, metadata
      properties: PropertySet
      distillation: DistillationCurve[]
      property_curves: PropertyCurve[]
    }
    class PropertyValue {
      property_id, value (canonical), unit (canonical)
      quality, confidence, uncertainty: Uncertainty
      source: Source, conditions: Conditions (T, p)
      method, assumptions, issues, trace?
      entered_value, entered_unit
    }
    class DistillationCurve {
      curve_type (TBP, D2892, D5236, D86, D1160, D2887, D7169)
      basis (volume|mass), percents[], temperatures[] K
      pressure?, quality, source, label, notes
    }
    class PropertyCurve {
      property_id, basis, mid_percents[], values[], unit, temperature?, quality, source
    }
    class BlendResult {
      id, name, engine_version, fractions (mass/volume/mole)
      properties: PropertyResult[], tbp?, d86?, issues, compatibility?, children: BlendResult[]
    }
    class PropertyResult {
      key, property_id, value, unit, status, rule, temperature, basis
      quality, confidence, uncertainty, low/high, assumptions, issues
      missing_components, calculated_value, trace: CalculationTrace
    }
    class CalculationTrace {
      method_id, method_name, reference, equation
      inputs: TraceInput[], parameters, intermediates, children: CalculationTrace[]
    }
    Material "1" o-- "*" PropertyValue
    Material "1" o-- "*" DistillationCurve
    Material "1" o-- "*" PropertyCurve
    BlendResult "1" o-- "*" PropertyResult
    BlendResult "1" o-- "*" BlendResult : sub-blends
    PropertyResult "1" o-- "1" CalculationTrace
    CalculationTrace "1" o-- "*" CalculationTrace : derived inputs
```

### 1.1 Enumerations

| Enum | Values |
|---|---|
| MaterialCategory | pure_component, pseudo_component, mixture, crude_oil, condensate, refinery_stream, intermediate, product_cut, blendstock, product, blend, gas, additive, water, solid, utility |
| Phase | gas, liquid, solid, multiphase, unknown |
| StreamRole | feed, product, intermediate, recycle, blend_component, stored, fuel, flare, loss, utility, effluent, unspecified |
| DataQuality | measured, reference, calculated, correlated, simulated, estimated, assumed |
| Confidence | high, medium, low, unreliable |
| Result status | calculated, measured, range, missing, not_blendable, error |
| Spec verdict | pass, marginal, fail, unknown |
| Issue severity | info, warning, error, critical |
| NodeType | receipt, dispatch, unit, tank, blender, mixer, splitter, header, flare, combustion, loss, utility |

### 1.2 Property definition (catalogue entry)

`id, name, symbol, group, dimension, canonical_unit, display_unit, units[], default_rule, alternative_rules[],
description, standards[], hard_min/max, typical_min/max, temperature_dependent, reference_temperature,
blend_confidence, blend_notes[], safety_critical, derived_from[], aliases[], method_uncertainty`.

### 1.3 Material document (JSON, as stored and as imported)

```json
{
  "id": "kerosene",
  "name": "Hydrotreated kerosene",
  "category": "blendstock",
  "phase": "liquid",
  "stream_role": "blend_component",
  "tags": ["sample"],
  "properties": [
    {"property": "density", "value": 800.0, "unit": "kg/m3", "temperature": 15.0, "temperature_unit": "degC",
     "quality": "measured", "uncertainty": 0.5, "uncertainty_unit": "kg/m3",
     "source": {"kind": "lab", "reference": "LIMS 2024-0815", "method": "ASTM D4052"}},
    {"property": "sulfur", "value": 5.0, "unit": "mg/kg", "quality": "measured"},
    {"property": "kinematic_viscosity", "value": 1.3, "unit": "cSt", "temperature": 40, "temperature_unit": "degC"}
  ],
  "distillation": [
    {"type": "D86", "basis": "volume", "unit": "degC", "quality": "measured",
     "points": [[0, 155], [10, 170], [50, 200], [90, 240], [95, 250], [100, 265]]}
  ],
  "property_curves": [
    {"property": "sulfur", "basis": "volume", "unit": "wt%", "points": [[5, 0.01], [50, 0.4], [90, 2.1]]}
  ]
}
```

On output, each property also carries `canonical_value` and `canonical_unit`. On input, any unit accepted for
the property's dimension may be used; composition units must match the property's allowed bases.

### 1.4 Property result (JSON excerpt)

```json
{
  "key": "kinematic_viscosity@313.15K", "property_id": "kinematic_viscosity", "value": 2.4928, "unit": "mm2/s",
  "status": "calculated", "rule_id": "refutas", "temperature": 313.15, "basis": "mass",
  "quality": "assumed", "confidence": "low",
  "uncertainty": {"std": 0.1246, "expanded": 0.2493, "coverage_factor": 2.0, "lower_bound": true,
                  "basis": "linear propagation (GUM); method: engineering-judgement default ...; input uncertainty unknown for ..."},
  "assumptions": ["all component viscosities at the same temperature"],
  "issues": [], "missing_components": [],
  "trace": {"method_id": "refutas", "equation": "VBN = 14.534 ln(ln(ν + 0.8)) + 10.975; ...",
            "inputs": [{"label": "ULSD", "value": 3.0, "unit": "mm2/s", "quality": "assumed",
                        "material_id": "ulsd", "property_id": "kinematic_viscosity"}],
            "parameters": {"basis": "mass", "fractions": [0.8068, 0.1932], "temperature_K": 313.15},
            "intermediates": {"component_indices": [15.17, 6.64], "blend_index": 13.52, "sensitivities": [0.62, 0.49]},
            "children": []}
}
```

### 1.5 Refinery network

```json
{"name": "Sample refinery",
 "nodes": [{"id": "crude_tank", "name": "Crude tankage", "type": "tank", "inventory_change": -5000, "inventory_std": 2000}],
 "streams": [{"id": "atres", "name": "Atmospheric residue", "source": "cdu", "target": "terminal", "role": "product",
              "mass_flow": 180000, "std": null, "composition": {"sulfur": 1.40}}]}
```

Flows are in kg/h. `mass_flow: null` means the stream is unmeasured. `std: null` uses the default meter uncertainty.
Composition values are wt% of the stream.

## 2. Persistence model

```mermaid
erDiagram
    projects ||--o{ materials : contains
    projects ||--o{ scenarios : contains
    materials ||--o{ material_versions : "has history"
    projects ||--o{ calculations : "optional scope"
    projects ||--o{ audit_events : "optional scope"

    projects {
      string id PK "uuid hex"
      string name
      text description
      json settings
      datetime created_at
      datetime updated_at
    }
    materials {
      int id PK
      string project_id FK
      string key "unique per project"
      string name
      string category
      int version
      json data "material document (1.3)"
      datetime created_at
      datetime updated_at
    }
    material_versions {
      int id PK
      int material_id FK
      int version
      json data "full document of that version"
      string note
      string actor
      datetime created_at
    }
    scenarios {
      string id PK
      string project_id FK
      string name
      string kind "blend | optimize | cuts | ..."
      json input
      string last_calculation_id
      datetime created_at
      datetime updated_at
    }
    calculations {
      string id PK
      string project_id "nullable, indexed"
      string kind "indexed"
      json input "self-contained canonical input"
      string input_hash "SHA-256, indexed"
      json result
      string status "ok | error"
      text error
      string engine_version
      float duration_ms
      string actor
      datetime created_at "indexed"
    }
    audit_events {
      int id PK
      datetime ts "indexed"
      string actor
      string action "e.g. material.update, calculation.run"
      string entity_type
      string entity_id
      string project_id "nullable, indexed"
      json details
      bool deleted
    }
```

### 2.1 Rules

* **Material keys** are unique per project (`uq_material_key`). Every create or update increments `version` and
  writes a `material_versions` row with the full document, actor and note. Deleting a project cascades to its
  materials, versions and scenarios. Calculations and audit events are kept.
* **Calculations** are immutable once written. `input` contains everything needed to reproduce the result
  (materials embedded, units canonical), and `input_hash = SHA-256(canonical JSON of {kind, input})`, so identical
  inputs can be found and compared across time.
* **Audit events** are append-only. The API exposes no update or delete for them. The `deleted` flag exists for
  administrative redaction in a later phase, not for normal use.
* JSON columns use SQLAlchemy's generic `JSON` type (SQLite JSON locally, `json` on PostgreSQL).

## 3. Import formats

| Format | Layout |
|---|---|
| CSV (long) | `material_id, material_name, category, phase, property, value, unit, quality, uncertainty, temperature, temperature_unit, source, method`, one row per value |
| CSV (wide) | `material_id, material_name[, category, phase]`, then one column per property: `density@15C [kg/m3]`, `sulfur [wt%]` |
| XLSX | sheet `materials` (long or wide) plus optional sheet `distillation` with `material_id, curve_type, basis, percent, temperature, unit` |
| JSON | `{"materials": [<material document>, ...]}`, a list, or one document |

Examples are in [`examples/`](../examples): `materials_long.csv`, `materials_wide.csv` and `crude_assay.json` (a
crude with a TBP curve and a sulfur distribution curve). A test keeps them valid.
