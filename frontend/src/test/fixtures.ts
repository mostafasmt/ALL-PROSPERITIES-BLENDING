// Shared test fixtures: a slice of the /units conversion table and property definitions as served by the API.
import type { PropertyDef, PropertyResult, UnitsDTO } from "../api/types";

export const UNITS: UnitsDTO = {
  temperature: {
    reference_unit: "K",
    units: [
      { unit: "K", factor: 1, offset: 0 },
      { unit: "degC", factor: 1, offset: 273.15 },
      { unit: "degF", factor: 5 / 9, offset: 273.15 - (32 * 5) / 9 },
    ],
  },
  density: {
    reference_unit: "kg/m3",
    units: [
      { unit: "kg/m3", factor: 1, offset: 0 },
      { unit: "g/cm3", factor: 1000, offset: 0 },
    ],
  },
};

function def(p: Partial<PropertyDef> & Pick<PropertyDef, "id" | "dimension" | "canonical_unit">): PropertyDef {
  return {
    name: p.id, symbol: "", group: "physical", display_unit: p.canonical_unit, units: [p.canonical_unit],
    default_rule: "linear_volume", alternative_rules: [], description: "", standards: [], hard_min: null, hard_max: null,
    typical_min: null, typical_max: null, temperature_dependent: false, reference_temperature: null,
    blend_confidence: "high", blend_notes: [], safety_critical: false, derived_from: [], aliases: [], ...p,
  } as PropertyDef;
}

export const FLASH = def({ id: "flash_point", dimension: "temperature", canonical_unit: "K", display_unit: "degC" });
export const DENSITY = def({ id: "density", dimension: "density", canonical_unit: "kg/m3" });
export const SULFUR = def({ id: "sulfur", dimension: "composition", canonical_unit: "wt%" });

export function result(p: Partial<PropertyResult> & Pick<PropertyResult, "property_id">): PropertyResult {
  return {
    key: p.property_id, name: p.property_id, unit: "K", value: null, status: "calculated", rule_id: "r", rule_name: "rule",
    temperature: null, basis: null, reference: "", equation: "", quality: "calculated", confidence: "medium",
    uncertainty: null, low: null, high: null, assumptions: [], issues: [], missing_components: [], calculated_value: null,
    trace: null, ...p,
  };
}
