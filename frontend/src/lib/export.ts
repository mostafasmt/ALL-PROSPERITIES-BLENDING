// Client-side CSV / JSON export with spreadsheet formula-injection protection.

import { triggerDownload } from "../api/client";

const INJECTION = /^[=+\-@\t\r]/;

export function csvCell(v: unknown): string {
  if (v === null || v === undefined) return "";
  let s = typeof v === "number" ? String(v) : String(v);
  if (typeof v === "string" && INJECTION.test(s)) s = `'${s}`;
  if (/[",\n\r]/.test(s)) s = `"${s.replace(/"/g, '""')}"`;
  return s;
}

export function toCsv(columns: string[], rows: Record<string, unknown>[]): string {
  const lines = [columns.map(csvCell).join(",")];
  for (const r of rows) lines.push(columns.map((c) => csvCell(r[c])).join(","));
  return lines.join("\n") + "\n";
}

export function downloadCsv(filename: string, columns: string[], rows: Record<string, unknown>[]): void {
  triggerDownload(new Blob([toCsv(columns, rows)], { type: "text/csv;charset=utf-8" }), filename);
}

export function downloadJson(filename: string, data: unknown): void {
  triggerDownload(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), filename);
}
