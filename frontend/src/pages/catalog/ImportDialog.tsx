// Import materials into the catalog from CSV, Excel or JSON with a preview: the browser shows the layout, the
// materials found and every row-level problem before anything is uploaded; the server validates again.

import { useState } from "react";
import type { ImportResult } from "../../api/catalog";
import { catalogApi } from "../../api/catalog";
import { Modal, Spinner, StatusBadge } from "../../components/ui";
import { parseFile, previewRows, type ParsedFile, type Preview } from "../../lib/importPreview";
import { useApp } from "../../state/AppContext";

const LONG_EXAMPLE = `material_id,material_name,category,phase,product_type,property,value,unit,temperature,quality,confidence,uncertainty,source
kero_t12,Kerosene tank 12,product,liquid,kerosene,density,801.2,kg/m3,15,measured,high,0.3,LIMS 4471
kero_t12,Kerosene tank 12,product,liquid,kerosene,flash_point,43,degC,,measured,high,1,ASTM D56`;

export function ImportDialog({ onClose, onImported }: { onClose: () => void; onImported: () => void }) {
  const { properties, units, handleError, notify } = useApp();
  const [file, setFile] = useState<File | null>(null);
  const [parsed, setParsed] = useState<ParsedFile | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [parseError, setParseError] = useState<string | null>(null);

  const choose = async (f: File) => {
    setFile(f);
    setResult(null);
    setParseError(null);
    try {
      const p = await parseFile(f);
      setParsed(p);
      setPreview(previewRows(p, properties, units));
    } catch (e) {
      setParsed(null);
      setPreview(null);
      setParseError(e instanceof Error ? e.message : String(e));
    }
  };
  const upload = async () => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await catalogApi.importFile(file);
      setResult(r);
      notify(`Imported: ${r.created.length} created, ${r.updated.length} updated, ${r.rejected.length} rejected`,
        r.rejected.length ? "info" : "success");
      onImported();
    } catch (e) {
      handleError(e);
    } finally {
      setBusy(false);
    }
  };
  const errors = preview?.issues.filter((i) => i.severity === "error") ?? [];
  const warnings = preview?.issues.filter((i) => i.severity === "warning") ?? [];

  return (
    <Modal title="Import materials" onClose={onClose} wide>
      <input type="file" accept=".csv,.xlsx,.json" aria-label="file to import"
        onChange={(e) => e.target.files?.[0] && choose(e.target.files[0])} />
      <details className="small">
        <summary>File formats</summary>
        <ul>
          <li><strong>Long CSV/XLSX</strong>: one row per value - <code>material_id, material_name, category, phase,
            property, value, unit, temperature, quality, confidence, uncertainty, source</code>, optionally
            <code> product_type, cas, formula, family, synonyms, refinery_sections, notes, references</code>.
            A row with a <code>component</code> column filled in is a composition line (unit wt%, vol% or mol%, one basis per material).</li>
          <li><strong>Wide CSV/XLSX</strong>: one row per material, columns such as <code>density [kg/m3]</code> or
            <code> kinematic_viscosity@40C [mm2/s]</code>. An XLSX sheet named <code>distillation</code>
            (material_id, curve_type, percent, temperature, unit, basis) adds curves.</li>
          <li><strong>JSON</strong>: a material, a list, or a catalog pack <code>{"{"}"materials": [...]{"}"}</code>
            (e.g. a previous catalog export).</li>
        </ul>
        <pre className="json">{LONG_EXAMPLE}</pre>
        <p>Quality, confidence, uncertainty and source columns are stored with each value (provenance is preserved);
          units are validated against each property's dimension - a density in °C or a sulfur content in mm²/s is rejected.</p>
      </details>
      {parseError && <p className="notice" role="alert">Cannot read the file: {parseError}</p>}
      {preview && parsed && (
        <div>
          <p>
            <StatusBadge tone={errors.length ? "critical" : warnings.length ? "warning" : "good"}
              label={errors.length ? `${errors.length} error(s)` : warnings.length ? `${warnings.length} warning(s)` : "no problems found"} />
            {" "}{preview.layout} layout · {preview.materials.length} material(s) · {preview.propertyCount} value(s)
            {preview.compositionRows ? ` · ${preview.compositionRows} composition line(s)` : ""}
            {parsed.sheets.length > 1 ? ` · sheets: ${parsed.sheets.join(", ")}` : ""}
          </p>
          {preview.materials.length > 0 && <p className="small muted">Materials: {preview.materials.slice(0, 30).join(", ")}
            {preview.materials.length > 30 ? ` … (+${preview.materials.length - 30})` : ""}</p>}
          {preview.issues.length > 0 && (
            <div className="table-wrap preview-issues">
              <table className="data compact">
                <thead><tr><th>Row</th><th>Severity</th><th>Message</th></tr></thead>
                <tbody>{preview.issues.slice(0, 200).map((i, k) => (
                  <tr key={k}><td className="num">{i.row ?? "—"}</td>
                    <td><StatusBadge tone={i.severity === "error" ? "critical" : "warning"} label={i.severity} /></td>
                    <td>{i.message}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {parsed.rows.length > 0 && (
            <details className="small"><summary>First rows</summary>
              <div className="table-wrap"><table className="data compact">
                <thead><tr>{parsed.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>{parsed.rows.slice(0, 8).map((r, i) => <tr key={i}>{parsed.columns.map((c) => <td key={c}>{String(r[c] ?? "")}</td>)}</tr>)}</tbody>
              </table></div>
            </details>
          )}
          <div className="row form-actions">
            <button type="button" onClick={upload} disabled={busy || errors.length > 0}
              title={errors.length ? "fix the errors first" : undefined}>{busy ? <Spinner /> : "Import"}</button>
            {errors.length > 0 && <span className="small muted">Fix the errors in the file and choose it again.</span>}
          </div>
        </div>
      )}
      {result && (
        <div className="notice">
          <p><strong>{result.created.length}</strong> created, <strong>{result.updated.length}</strong> updated,
            <strong> {result.rejected.length}</strong> rejected.</p>
          {result.rejected.length > 0 && <ul className="small">{result.rejected.map((r) => <li key={r.id}><code>{r.id}</code>: {r.error}</li>)}</ul>}
          {result.issues.length > 0 && <ul className="small">{result.issues.map((i, k) => <li key={k}>{i.message}</li>)}</ul>}
        </div>
      )}
    </Modal>
  );
}
