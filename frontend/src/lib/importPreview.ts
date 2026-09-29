// Client-side preview of a catalog import (CSV / XLSX / JSON) before it is sent to the server.
//
// The browser parses the file, detects the layout and flags problems row by row (unknown property,
// value that is not a number, unit that does not belong to the property's dimension, composition rows
// on mixed bases, invalid quality/confidence labels). The server repeats every check on upload - this
// preview only lets the user see and fix problems first. Nothing is converted or rounded here.

import Papa from "papaparse";
import type { PropertyDef, Quality, UnitsDTO } from "../api/types";

export type Layout = "long" | "wide" | "json";

export interface PreviewIssue {
  row: number | null; // 1-based spreadsheet row (header = 1); null for file-level messages
  severity: "error" | "warning";
  message: string;
}

export interface ParsedFile {
  format: "csv" | "xlsx" | "json";
  columns: string[];
  rows: Record<string, unknown>[];
  sheets: string[];
  json?: unknown;
}

export interface Preview {
  layout: Layout;
  materials: string[];
  propertyCount: number;
  compositionRows: number;
  issues: PreviewIssue[];
}

export const MAX_PREVIEW_ROWS = 20000;
const QUALITIES: Quality[] = ["measured", "reference", "calculated", "correlated", "simulated", "estimated", "assumed"];
const CONFIDENCES = ["high", "medium", "low", "unreliable"];
const COMPOSITION_BASES: Record<string, string> = { "wt%": "mass", "mass%": "mass", "vol%": "volume", "mol%": "mole",
  "mole%": "mole" };
const HEADER = /^\s*([^@[\]]+?)\s*(?:@\s*(-?[\d.]+)\s*C)?\s*(?:\[\s*(.+?)\s*\])?\s*$/;
// Catalog metadata columns that are not properties (kept by the server as entry metadata).
const META_COLUMNS = new Set(["material_id", "material_name", "category", "phase", "stream_role", "product_type", "cas",
  "formula", "family", "synonyms", "refinery_sections", "notes", "references", "description", "tags", ""]);

function ext(name: string): string {
  return name.toLowerCase().split(".").pop() ?? "";
}

export async function parseFile(file: File): Promise<ParsedFile> {
  const kind = ext(file.name);
  if (kind === "csv") {
    const text = await file.text();
    return parseCsv(text);
  }
  if (kind === "json") {
    const json = JSON.parse(await file.text()) as unknown;
    return { format: "json", columns: [], rows: [], sheets: [], json };
  }
  if (kind === "xlsx") {
    const { default: readXlsxFile, readSheetNames } = await import("read-excel-file");
    const sheets = await readSheetNames(file);
    const main = sheets.find((s) => s.toLowerCase() === "materials") ?? sheets[0];
    const table = await readXlsxFile(file, { sheet: main });
    const [head, ...body] = table;
    const columns = (head ?? []).map((c) => String(c ?? "").trim());
    const rows = body.slice(0, MAX_PREVIEW_ROWS).map((r) => Object.fromEntries(columns.map((c, i) => [c, r[i] ?? ""])));
    return { format: "xlsx", columns, rows, sheets };
  }
  throw new Error("unsupported file type: use .csv, .xlsx or .json");
}

export function parseCsv(text: string): ParsedFile {
  const res = Papa.parse<Record<string, unknown>>(text, { header: true, skipEmptyLines: "greedy", dynamicTyping: false,
    transformHeader: (h) => h.trim() });
  const columns = res.meta.fields ?? [];
  return { format: "csv", columns, rows: res.data.slice(0, MAX_PREVIEW_ROWS), sheets: [] };
}

function resolverFor(properties: PropertyDef[]): (name: string) => PropertyDef | undefined {
  const idx = new Map<string, PropertyDef>();
  const key = (s: string) => s.toLowerCase().replace(/[\s_\-]+/g, "");
  for (const p of properties) {
    for (const n of [p.id, p.name, p.symbol, ...p.aliases]) if (n) idx.set(key(n), p);
  }
  return (name) => idx.get(key(name));
}

/** Whether ``unit`` is a known unit of the property's dimension (unknown spellings are left to the server). */
export function unitStatus(def: PropertyDef, unit: string, units: UnitsDTO): "ok" | "unknown" | "wrong" {
  if (!unit) return "ok"; // canonical unit assumed by the server
  if (def.units.includes(unit)) return "ok";
  const dim = units[def.dimension];
  if (dim?.units.some((u) => u.unit === unit)) return "ok";
  for (const [name, d] of Object.entries(units)) {
    if (name !== def.dimension && d.units.some((u) => u.unit === unit)) return "wrong";
  }
  return "unknown";
}

function num(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v !== "string" || v.trim() === "") return null;
  const n = Number(v.trim());
  return Number.isFinite(n) ? n : null;
}

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v).trim());

export function previewRows(parsed: ParsedFile, properties: PropertyDef[], units: UnitsDTO): Preview {
  if (parsed.format === "json") return previewJson(parsed.json);
  const resolve = resolverFor(properties);
  const issues: PreviewIssue[] = [];
  const materials = new Set<string>();
  let propertyCount = 0;
  let compositionRows = 0;
  if (!parsed.rows.length) issues.push({ row: null, severity: "error", message: "the file has no data rows" });
  if (!parsed.columns.includes("material_id")) {
    issues.push({ row: null, severity: "error", message: "a 'material_id' column is required" });
  }
  const layout: Layout = parsed.columns.includes("property") ? "long" : "wide";
  if (layout === "long") {
    const bases = new Map<string, string>();
    parsed.rows.forEach((r, i) => {
      const row = i + 2;
      const mid = str(r.material_id);
      if (!mid) {
        issues.push({ row, severity: "error", message: "material_id is empty" });
        return;
      }
      materials.add(mid);
      if (str(r.value) === "") return;
      const component = str(r.component);
      const unit = str(r.unit);
      if (num(r.value) === null) issues.push({ row, severity: "error", message: `value '${str(r.value)}' is not a number` });
      if (component) {
        compositionRows++;
        const basis = COMPOSITION_BASES[unit.toLowerCase()];
        if (!basis) {
          issues.push({ row, severity: "error", message: `composition of '${mid}': unit must be wt%, vol% or mol% (got '${unit || "–"}')` });
        } else if (bases.has(mid) && bases.get(mid) !== basis) {
          issues.push({ row, severity: "error", message: `composition of '${mid}' mixes ${bases.get(mid)} and ${basis} bases` });
        } else bases.set(mid, basis);
        return;
      }
      const def = resolve(str(r.property));
      if (!def) {
        issues.push({ row, severity: "error", message: `unknown property '${str(r.property)}'` });
        return;
      }
      propertyCount++;
      const us = unitStatus(def, unit, units);
      if (us === "wrong") issues.push({ row, severity: "error", message: `unit '${unit}' is not a ${def.dimension} unit (${def.name})` });
      else if (us === "unknown") issues.push({ row, severity: "warning", message: `unit '${unit}' not recognised in the browser; the server will check it` });
      const q = str(r.quality).toLowerCase();
      if (q && !QUALITIES.includes(q as Quality)) issues.push({ row, severity: "error", message: `quality '${q}' is not one of ${QUALITIES.join(", ")}` });
      const c = str(r.confidence).toLowerCase();
      if (c && !CONFIDENCES.includes(c)) issues.push({ row, severity: "error", message: `confidence '${c}' is not one of ${CONFIDENCES.join(", ")}` });
      if (str(r.uncertainty) && num(r.uncertainty) === null) issues.push({ row, severity: "error", message: "uncertainty is not a number" });
      if (!str(r.source) && !str(r.quality)) issues.push({ row, severity: "warning", message: `${def.name}: no source or quality given - it will be recorded as 'measured' from this file` });
    });
  } else {
    const propCols: { col: string; def: PropertyDef; unit: string }[] = [];
    for (const col of parsed.columns) {
      if (META_COLUMNS.has(col)) continue;
      const m = HEADER.exec(col);
      const def = m ? resolve(m[1]) : undefined;
      if (!m || !def) {
        issues.push({ row: 1, severity: "warning", message: `column '${col}' is not a property and will be ignored` });
        continue;
      }
      const unit = m[3] ?? "";
      const us = unitStatus(def, unit, units);
      if (us === "wrong") issues.push({ row: 1, severity: "error", message: `column '${col}': '${unit}' is not a ${def.dimension} unit` });
      propCols.push({ col, def, unit });
    }
    parsed.rows.forEach((r, i) => {
      const mid = str(r.material_id);
      if (!mid) {
        issues.push({ row: i + 2, severity: "error", message: "material_id is empty" });
        return;
      }
      materials.add(mid);
      for (const pc of propCols) {
        const v = str(r[pc.col]);
        if (!v) continue;
        propertyCount++;
        if (num(v) === null) issues.push({ row: i + 2, severity: "error", message: `${pc.col}: '${v}' is not a number` });
      }
    });
  }
  return { layout, materials: [...materials], propertyCount, compositionRows, issues };
}

function previewJson(json: unknown): Preview {
  const issues: PreviewIssue[] = [];
  let list: unknown[] = [];
  if (Array.isArray(json)) list = json;
  else if (json && typeof json === "object" && Array.isArray((json as { materials?: unknown[] }).materials)) {
    list = (json as { materials: unknown[] }).materials;
  } else if (json && typeof json === "object") list = [json];
  const materials: string[] = [];
  let propertyCount = 0;
  let compositionRows = 0;
  list.forEach((m, i) => {
    const d = m as { id?: unknown; properties?: unknown[]; composition?: unknown[] };
    if (!d || typeof d !== "object" || !d.id) {
      issues.push({ row: null, severity: "error", message: `entry ${i + 1} has no 'id'` });
      return;
    }
    materials.push(String(d.id));
    propertyCount += Array.isArray(d.properties) ? d.properties.length : 0;
    compositionRows += Array.isArray(d.composition) ? d.composition.length : 0;
  });
  if (!list.length) issues.push({ row: null, severity: "error", message: "no materials found in the JSON document" });
  return { layout: "json", materials, propertyCount, compositionRows, issues };
}
