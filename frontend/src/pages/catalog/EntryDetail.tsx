// One catalog entry: identification, provenance of every value, completeness, and the actions that apply to it.

import { useQuery } from "@tanstack/react-query";
import { Copy, Pencil, Sparkles, Split, Trash2, X } from "lucide-react";
import { useState } from "react";
import { catalogApi, humanize, ORIGIN_LABEL, type EstimateDTO, type PseudoResult } from "../../api/catalog";
import type { ConfidenceLabel, PropertyEntry, Quality } from "../../api/types";
import { LineChart } from "../../components/charts";
import { CompletenessMeter, CompletenessTable } from "../../components/completeness";
import { Collapsible, ConfidenceBadge, IssueList, QualityTag, Spinner, StatusBadge } from "../../components/ui";
import { fmt, fmtUnc } from "../../lib/format";
import { toDisplay, unitLabel } from "../../lib/units";
import { useApp } from "../../state/AppContext";
import { useSelection } from "../../state/selection";

export function EntryDetail({ id, onClose, onOpen, onEdit, onAddToProject, onChanged }: {
  id: string; onClose: () => void; onOpen: (id: string) => void; onEdit: (id: string) => void;
  onAddToProject: (ids: string[]) => void; onChanged: () => void;
}) {
  const { handleError, notify } = useApp();
  const selection = useSelection();
  const { data: e, isLoading, error, refetch } = useQuery({ queryKey: ["catalog-entry", id], queryFn: () => catalogApi.get(id) });
  const [estimates, setEstimates] = useState<EstimateDTO[] | null>(null);
  const [pseudo, setPseudo] = useState<PseudoResult | null>(null);
  const [nPseudo, setNPseudo] = useState(8);
  const [busy, setBusy] = useState(false);

  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  };
  if (isLoading) return <aside className="card detail-panel"><Spinner /></aside>;
  if (error || !e) return <aside className="card detail-panel"><p className="notice">{String((error as Error)?.message)}</p></aside>;
  const d = e.data;
  const selected = selection.items.some((x) => x.id === e.id);

  return (
    <aside className="card detail-panel" aria-label={`details of ${e.name}`}>
      <header className="card-head">
        <h2>{e.name}</h2>
        <button type="button" className="link" onClick={onClose} aria-label="close details"><X size={16} /></button>
      </header>
      <div className="card-body">
        <div className="row wrap">
          <span className={`tag origin-${e.origin}`}>{ORIGIN_LABEL[e.origin]}</span>
          {e.template && <StatusBadge tone="warning" label="generic template" title="typical values - not a specific material" />}
          {e.read_only && <StatusBadge tone="neutral" label="read-only" title="duplicate to edit" />}
          <span className="muted small">v{e.version} · {e.property_count} properties</span>
        </div>
        <div className="row wrap actions">
          <button type="button" onClick={() => selection.toggle({ id: e.id, name: e.name, category: e.category,
            phase: e.phase, ready: e.completeness.ready })}>{selected ? "Unselect" : "Select"}</button>
          <button type="button" className="secondary" onClick={() => onAddToProject([e.id])}>Add to project</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => act(async () => {
            const c = await catalogApi.duplicate(e.id);
            notify(`Editable copy “${c.name}” created`, "success");
            onChanged();
            onOpen(c.id);
          })}><Copy size={14} aria-hidden="true" /> Duplicate</button>
          {!e.read_only && <button type="button" className="secondary" onClick={() => onEdit(e.id)}>
            <Pencil size={14} aria-hidden="true" /> Edit</button>}
          {!e.read_only && <button type="button" className="danger" disabled={busy} onClick={() => {
            if (!window.confirm(`Delete “${e.name}” from the catalog? Projects keep their own copies.`)) return;
            void act(async () => { await catalogApi.remove(e.id); onChanged(); onClose(); });
          }}><Trash2 size={14} aria-hidden="true" /> Delete</button>}
        </div>

        <dl className="detail-grid small">
          <dt>ID</dt><dd><code>{e.id}</code></dd>
          <dt>Category / phase</dt><dd>{humanize(e.category)} · {e.phase}</dd>
          {d.product_type && <><dt>Product type</dt><dd>{humanize(d.product_type)}</dd></>}
          {d.family && <><dt>Family</dt><dd>{humanize(d.family)}</dd></>}
          {d.cas && <><dt>CAS</dt><dd>{d.cas}</dd></>}
          {d.formula && <><dt>Formula</dt><dd>{d.formula}</dd></>}
          {d.synonyms?.length ? <><dt>Synonyms</dt><dd>{d.synonyms.join(", ")}</dd></> : null}
          {d.refinery_sections?.length ? <><dt>Refinery sections</dt><dd>{d.refinery_sections.map(humanize).join(", ")}</dd></> : null}
          <dt>Source pack</dt><dd>{e.pack || "—"}</dd>
        </dl>
        {d.description && <p className="small">{d.description}</p>}
        {d.notes && <p className="small muted">{d.notes}</p>}

        {d.composition?.length ? (
          <>
            <h3>Composition ({d.composition_basis} basis)</h3>
            <ul className="small">{d.composition.map((c) => (
              <li key={c.component}><button type="button" className="link" onClick={() => onOpen(c.component)}>{c.component}</button>
                {" "}{fmt(c.amount, 4)} {d.composition_basis === "mass" ? "wt%" : d.composition_basis === "volume" ? "vol%" : "mol%"}</li>
            ))}</ul>
          </>
        ) : null}

        <h3>Completeness</h3>
        <CompletenessMeter summary={e.completeness} />
        <Collapsible title="Required and recommended properties" defaultOpen={!e.completeness.ready}>
          <CompletenessTable report={e.completeness_report} />
        </Collapsible>
        <div className="row wrap">
          <button type="button" className="secondary" disabled={busy} onClick={() => act(async () => {
            setEstimates((await catalogApi.estimate(e.id, false)).estimates);
          })}><Sparkles size={14} aria-hidden="true" /> Estimate missing properties</button>
          {e.has_distillation && <button type="button" className="secondary" disabled={busy} onClick={() => act(async () => {
            setPseudo(await catalogApi.pseudo({ catalog_id: e.id, n: nPseudo }));
          })}><Split size={14} aria-hidden="true" /> Pseudo-components</button>}
          {e.has_distillation && <label className="small">n = <input type="number" min={2} max={50} value={nPseudo}
            className="narrow" aria-label="number of pseudo-components"
            onChange={(ev) => setNPseudo(Math.max(2, Math.min(50, parseInt(ev.target.value || "8", 10))))} /></label>}
        </div>
        {estimates && <EstimatePreview estimates={estimates} readOnly={e.read_only} busy={busy} onApply={() => act(async () => {
          const r = await catalogApi.estimate(e.id, true);
          notify(`${r.applied} estimated value(s) added (labelled correlated/estimated)`, "success");
          setEstimates(null);
          await refetch();
          onChanged();
        })} onClose={() => setEstimates(null)} />}
        {pseudo && <PseudoPreview result={pseudo} busy={busy} onSave={() => act(async () => {
          const r = await catalogApi.pseudo({ catalog_id: e.id, n: nPseudo, save: true, prefix: `${e.id}-pc${nPseudo}-` });
          notify(`${r.saved.length} pseudo-components saved to the catalog`, "success");
          setPseudo(null);
          onChanged();
        })} onClose={() => setPseudo(null)} />}

        <h3>Properties ({d.properties.length})</h3>
        <PropertyTable rows={d.properties} />
        {d.distillation.length > 0 && (
          <>
            <h3>Distillation</h3>
            <LineChart title="Distillation curves" xLabel="% distilled" yLabel="T [°C]" height={200}
              series={d.distillation.map((c, i) => ({ id: `${c.type}-${i}`, label: c.type,
                points: c.points.map(([p, t]) => [p, c.unit === "K" ? t - 273.15 : c.unit === "degF" ? (t - 32) / 1.8 : t] as [number, number]) }))} />
          </>
        )}
        {d.references?.length ? <Collapsible title="References">
          <ul className="small">{d.references.map((r) => <li key={r}>{r}</li>)}</ul></Collapsible> : null}
        {e.issues.length > 0 && <Collapsible title={`Load messages (${e.issues.length})`}><IssueList issues={e.issues} /></Collapsible>}
      </div>
    </aside>
  );
}

function PropertyTable({ rows }: { rows: PropertyEntry[] }) {
  const { propertyById, units, prefs } = useApp();
  if (!rows.length) return <p className="muted small">No property values yet. Unknown properties may be left out and
    added or estimated later.</p>;
  const sorted = [...rows].sort((a, b) => (propertyById[a.property]?.name ?? a.property)
    .localeCompare(propertyById[b.property]?.name ?? b.property));
  return (
    <div className="table-wrap">
      <table className="data compact">
        <thead><tr><th>Property</th><th className="num">Value</th><th>Quality</th>
          <th className="num">± u</th></tr></thead>
        <tbody>{sorted.map((r, i) => {
          const def = propertyById[r.property];
          const disp = r.canonical_value !== undefined && def
            ? toDisplay(units, prefs.units, def, r.canonical_value, r.canonical_unit ?? def.canonical_unit)
            : { value: r.value, unit: r.unit ?? "" };
          const src = [r.source?.reference, r.source?.method ?? r.method].filter(Boolean).join(" · ");
          return (
            <tr key={`${r.property}-${i}`}>
              <td title={def?.description}>{def?.name ?? r.property}
                {r.temperature != null && <span className="muted small"> @ {fmt(r.temperature, 4)} {unitLabel(r.temperature_unit ?? "degC")}</span>}
                {src && <div className="muted small source-line" title={src}>{src}</div>}</td>
              <td className="num nowrap">{fmt(disp.value, 5)} <span className="muted small">{unitLabel(disp.unit)}</span></td>
              <td className="stack"><QualityTag value={(r.quality ?? "measured") as Quality} />
                {r.confidence ? <ConfidenceBadge value={r.confidence as ConfidenceLabel} /> : null}</td>
              <td className="num">{r.uncertainty != null ? fmtUnc(r.uncertainty) : "—"}</td>
            </tr>
          );
        })}</tbody>
      </table>
    </div>
  );
}

function EstimatePreview({ estimates, readOnly, busy, onApply, onClose }: {
  estimates: EstimateDTO[]; readOnly: boolean; busy: boolean; onApply: () => void; onClose: () => void;
}) {
  const { propertyById } = useApp();
  return (
    <div className="notice">
      <div className="row"><strong>{estimates.length ? `${estimates.length} estimates available` : "Nothing can be estimated from the data present"}</strong>
        <button type="button" className="link" onClick={onClose} aria-label="close estimates"><X size={14} /></button></div>
      {estimates.length > 0 && (
        <table className="data compact">
          <thead><tr><th>Property</th><th className="num">Value</th><th>Unit</th><th>Method</th><th className="num">± u</th></tr></thead>
          <tbody>{estimates.map((x, i) => (
            <tr key={`${x.property_id}-${i}`}><td>{propertyById[x.property_id]?.name ?? x.property_id}
              {x.temperature != null && <span className="muted small"> @ {fmt(x.temperature - 273.15, 4)} °C</span>}</td>
              <td className="num">{fmt(x.value, 4)}</td><td>{unitLabel(x.unit)}</td>
              <td className="small" title={x.reference}>{x.method}</td><td className="num">{fmtUnc(x.uncertainty)}</td></tr>
          ))}</tbody>
        </table>
      )}
      <p className="small muted">Estimates never replace existing values; they are stored as correlated/estimated with
        their method, reference and uncertainty.</p>
      {estimates.length > 0 && (readOnly
        ? <p className="small">This entry is read-only: duplicate it to store estimates.</p>
        : <button type="button" onClick={onApply} disabled={busy}>Add estimates to this entry</button>)}
    </div>
  );
}

function PseudoPreview({ result, busy, onSave, onClose }: {
  result: PseudoResult; busy: boolean; onSave: () => void; onClose: () => void;
}) {
  const val = (d: PseudoResult["pseudo_components"][number]["data"], pid: string) =>
    d.properties.find((p) => p.property === pid);
  return (
    <div className="notice">
      <div className="row"><strong>{result.pseudo_components.length} pseudo-components</strong>
        <button type="button" className="link" onClick={onClose} aria-label="close pseudo-components"><X size={14} /></button></div>
      <table className="data compact">
        <thead><tr><th>Pseudo-component</th><th className="num">NBP °C</th><th className="num">SG</th><th className="num">MW</th>
          <th className="num">Yield vol%</th></tr></thead>
        <tbody>{result.pseudo_components.map((p) => {
          const nbp = val(p.data, "normal_boiling_point");
          return (
            <tr key={p.id}><td>{p.name}</td>
              <td className="num">{nbp ? fmt((nbp.canonical_value ?? nbp.value) - 273.15, 4) : "—"}</td>
              <td className="num">{fmt(val(p.data, "specific_gravity")?.value, 4)}</td>
              <td className="num">{fmt(val(p.data, "molecular_weight")?.value, 4)}</td>
              <td className="num">{fmt((p.data.metadata?.yield_vol as number | undefined) ?? null, 4)}</td></tr>
          );
        })}</tbody>
      </table>
      <button type="button" onClick={onSave} disabled={busy}>Save to catalog</button>
    </div>
  );
}
