// Display-unit conversion using the conversion table served by GET /units.
// Values arrive from the API in each property's canonical unit; the user's
// preferred unit per dimension is applied only for display.

import type { PropertyDef, UnitsDTO } from "../api/types";

export type UnitPrefs = Record<string, string>;

export const DEFAULT_PREFS: UnitPrefs = {
  temperature: "degC",
  pressure: "kPa",
  density: "kg/m3",
  kinematic_viscosity: "mm2/s",
  dynamic_viscosity: "mPa*s",
  specific_energy: "MJ/kg",
};

function entry(units: UnitsDTO, dimension: string, unit: string) {
  return units[dimension]?.units.find((u) => u.unit === unit);
}

/** Convert an absolute value (offsets honoured). Returns null when the units are not in the table. */
export function convertValue(units: UnitsDTO, dimension: string, value: number, from: string, to: string): number | null {
  if (from === to) return value;
  const a = entry(units, dimension, from);
  const b = entry(units, dimension, to);
  if (!a || !b) return null;
  const ref = value * a.factor + a.offset;
  return (ref - b.offset) / b.factor;
}

/** Convert a difference / uncertainty (no offset). */
export function convertDelta(units: UnitsDTO, dimension: string, value: number, from: string, to: string): number | null {
  if (from === to) return value;
  const a = entry(units, dimension, from);
  const b = entry(units, dimension, to);
  if (!a || !b) return null;
  return (value * a.factor) / b.factor;
}

export interface Displayed {
  value: number | null;
  unit: string;
}

/** Canonical value -> user's preferred display unit for this property. */
export function toDisplay(units: UnitsDTO, prefs: UnitPrefs, def: PropertyDef | undefined, value: number | null,
  canonicalUnit: string, delta = false): Displayed {
  if (!def) return { value, unit: canonicalUnit };
  const target = prefs[def.dimension] ?? def.display_unit ?? canonicalUnit;
  if (def.dimension === "composition" || target === canonicalUnit) return { value, unit: canonicalUnit };
  const fn = delta ? convertDelta : convertValue;
  // A missing value still reports the unit its column is displayed in (probe the conversion with 1).
  const v = fn(units, def.dimension, value ?? 1, canonicalUnit, target);
  if (v === null) return { value, unit: canonicalUnit };
  return { value: value === null || value === undefined ? value : v, unit: target };
}

export function unitLabel(unit: string): string {
  const map: Record<string, string> = {
    degC: "°C", degF: "°F", degR: "°R", "mm2/s": "mm²/s", m3: "m³", "kg/m3": "kg/m³", "mPa*s": "mPa·s",
    "kJ/(kg*K)": "kJ/(kg·K)", "W/(m*K)": "W/(m·K)", "-": "", "g/cm3": "g/cm³", "lb/ft3": "lb/ft³", "MJ/m3": "MJ/m³",
  };
  return map[unit] ?? unit;
}
