// Material catalog: search, filter, select and manage every material the application knows - built-in
// petroleum templates, pure compounds, gases and mixtures, utilities, chemicals, catalysts, samples, plugins,
// imported and custom materials. Any number of entries of any kind can be selected for a blend or a project.

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { createColumnHelper, flexRender, getCoreRowModel, useReactTable, type SortingState } from "@tanstack/react-table";
import { Beaker, Download, FlaskConical, Layers, PackagePlus, Plus, Search, Trash2, Upload, X } from "lucide-react";
import { useMemo, useState } from "react";
import { ApiError } from "../api/client";
import {
  FACETS, ORIGIN_LABEL, catalogApi, humanize, type CatalogQuery, type CatalogSummary, type FacetName, type Taxonomy,
} from "../api/catalog";
import { useDebounced } from "../components/CatalogPicker";
import { CompletenessMeter } from "../components/completeness";
import { EmptyState, Field, Spinner, StatusBadge } from "../components/ui";
import { fmt } from "../lib/format";
import { toDisplay, unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";
import { useSelection, type SelectedEntry } from "../state/selection";
import { CompoundDialog } from "./catalog/CompoundDialog";
import { EntryDetail } from "./catalog/EntryDetail";
import { ImportDialog } from "./catalog/ImportDialog";
import { MaterialForm } from "./catalog/MaterialForm";

const PAGE = 50;
const FACET_LABEL: Record<FacetName, string> = { category: "Category", phase: "Phase", product_type: "Product type",
  family: "Chemical family", origin: "Source" };
const SORTABLE: Record<string, string> = { name: "name", category: "category", origin: "origin",
  completeness: "completeness", updated: "updated" };

type Dialog = { kind: "new" } | { kind: "edit"; id: string } | { kind: "compound" } | { kind: "import" } | null;

export function toSelected(e: CatalogSummary): SelectedEntry {
  return { id: e.id, name: e.name, category: e.category, phase: e.phase, ready: e.completeness?.ready };
}

export default function Catalog() {
  const { handleError, notify, project, properties, propertyById, units, prefs } = useApp();
  const qc = useQueryClient();
  const selection = useSelection();
  const [text, setText] = useState("");
  const [filters, setFilters] = useState<Omit<CatalogQuery, "q" | "offset" | "limit" | "sort">>({});
  const [sorting, setSorting] = useState<SortingState>([]);
  const [offset, setOffset] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialog>(null);
  const q = useDebounced(text.trim(), 250);
  const sort = sorting[0] ? `${sorting[0].desc ? "-" : ""}${SORTABLE[sorting[0].id] ?? "name"}` : q ? "relevance" : "name";
  const query: CatalogQuery = { ...filters, q, sort, limit: PAGE, offset };
  const search = useQuery({ queryKey: ["catalog", query], queryFn: () => catalogApi.search(query),
    placeholderData: keepPreviousData });
  const taxonomy = useQuery({ queryKey: ["taxonomy"], queryFn: catalogApi.taxonomy, staleTime: 600_000 });
  const setFilter = (patch: Partial<CatalogQuery>) => { setFilters((f) => ({ ...f, ...patch })); setOffset(0); };
  const refresh = () => qc.invalidateQueries({ queryKey: ["catalog"] });

  const addToProject = async (ids: string[]) => {
    if (!project) return notify("Select or create a project on the dashboard first.", "error");
    try {
      const r = await catalogApi.addToProject(project.id, ids);
      notify(`Added ${r.added.length} material(s) to project “${project.name}”`, "success");
    } catch (e) {
      if (e instanceof ApiError && e.code === "MATERIAL.EXISTS"
        && window.confirm(`${e.message}. Replace the project copies with the catalog versions (a new version is kept)?`)) {
        try {
          const r = await catalogApi.addToProject(project.id, ids, true);
          notify(`Project updated: ${r.added.length} added, ${r.updated.length} replaced`, "success");
        } catch (e2) {
          handleError(e2);
        }
      } else handleError(e);
    }
  };

  const col = createColumnHelper<CatalogSummary>();
  const headline = (e: CatalogSummary, pid: string) => {
    const h = e.completeness?.headline?.[pid];
    if (!h) return <span className="muted">—</span>;
    const d = toDisplay(units, prefs.units, propertyById[pid], h.value, h.unit);
    return <span title={`${h.quality}${h.temperature ? ` at ${fmt(h.temperature - 273.15, 4)} °C` : ""}`}
      className={h.quality === "estimated" || h.quality === "assumed" ? "estimated" : undefined}>
      {fmt(d.value, 4)} <span className="muted small">{unitLabel(d.unit)}</span></span>;
  };
  const columns = useMemo(() => [
    col.display({ id: "select", enableSorting: false, header: () => <span className="sr-only">select</span>,
      cell: ({ row }) => <input type="checkbox" checked={selection.items.some((x) => x.id === row.original.id)}
        aria-label={`select ${row.original.name}`} onChange={() => selection.toggle(toSelected(row.original))}
        onClick={(ev) => ev.stopPropagation()} /> }),
    col.accessor("name", { header: "Material", cell: ({ row }) => (
      <div><span className="strong">{row.original.name}</span>
        {row.original.template && <span className="tag" title="generic typical values, not a specific material">template</span>}
        <div className="muted small">{[row.original.formula, row.original.cas, row.original.id].filter(Boolean).join(" · ")}</div>
      </div>) }),
    col.accessor("category", { header: "Category", cell: ({ row }) => <div>{humanize(row.original.category)}
      <div className="muted small">{humanize(row.original.product_type ?? row.original.family)}</div></div> }),
    col.accessor("phase", { header: "Phase", enableSorting: false }),
    col.display({ id: "density", header: "Density", cell: ({ row }) => headline(row.original, "density") }),
    col.display({ id: "sulfur", header: "Sulfur", cell: ({ row }) => headline(row.original, "sulfur") }),
    col.display({ id: "mw", header: "MW", cell: ({ row }) => headline(row.original, "molecular_weight") }),
    col.accessor((r) => r.completeness?.score ?? 0, { id: "completeness", header: "Completeness",
      cell: ({ row }) => <CompletenessMeter summary={row.original.completeness} compact /> }),
    col.accessor("origin", { header: "Source", cell: ({ row }) => <span className={`tag origin-${row.original.origin}`}
      title={row.original.pack}>{ORIGIN_LABEL[row.original.origin] ?? row.original.origin}</span> }),
  ], [selection.items, units, prefs.units, propertyById]);
  const table = useReactTable({ data: search.data?.items ?? [], columns, getCoreRowModel: getCoreRowModel(),
    manualSorting: true, state: { sorting, columnVisibility: openId ? { density: false, sulfur: false, mw: false, phase: false, origin: false } : {} },
    onSortingChange: (u) => { setSorting(u); setOffset(0); } });

  const total = search.data?.total ?? 0;
  const facets = search.data?.facets;
  const anyFilter = Object.values(filters).some((v) => (Array.isArray(v) ? v.length : v !== undefined && v !== ""));

  return (
    <div className="page catalog-page">
      <div className="page-head">
        <h1>Material catalog</h1>
        <div className="row wrap">
          <button type="button" onClick={() => setDialog({ kind: "new" })}><Plus size={14} aria-hidden="true" /> New material</button>
          <button type="button" className="secondary" onClick={() => setDialog({ kind: "compound" })}>
            <FlaskConical size={14} aria-hidden="true" /> Add pure compound</button>
          <button type="button" className="secondary" onClick={() => setDialog({ kind: "import" })}>
            <Upload size={14} aria-hidden="true" /> Import</button>
          <a className="button secondary" href={catalogApi.exportUrl("xlsx", selection.items.map((x) => x.id))} download>
            <Download size={14} aria-hidden="true" /> Export {selection.items.length ? "selection" : "all"}</a>
        </div>
      </div>
      <p className="muted small">Every entry carries its data quality, confidence, uncertainty and source. Generic
        templates hold <em>typical</em> values (estimated, low confidence) - replace them with measured data for design
        or product release.</p>

      <div className="catalog-layout">
        <aside className="card filters" aria-label="filters">
          <label className="search-box"><Search size={14} aria-hidden="true" />
            <input type="search" value={text} onChange={(e) => { setText(e.target.value); setOffset(0); }}
              placeholder="Name, synonym, CAS, formula…" aria-label="search catalog" /></label>
          {FACETS.map((f) => (
            <FacetGroup key={f} name={f} values={facets?.[f] ?? []} selected={(filters[f] as string[] | undefined) ?? []}
              onChange={(v) => setFilter({ [f]: v.length ? v : undefined })} />
          ))}
          <SectionFilter taxonomy={taxonomy.data} value={filters.section} onChange={(section) => setFilter({ section })} />
          <PropertyRangeFilter value={filters} properties={properties} onChange={setFilter} />
          <label className="check"><input type="checkbox" checked={filters.ready === true}
            onChange={(e) => setFilter({ ready: e.target.checked ? true : undefined })} /> required properties complete</label>
          <label className="check"><input type="checkbox" checked={filters.template === false}
            onChange={(e) => setFilter({ template: e.target.checked ? false : undefined })} /> hide generic templates</label>
          {anyFilter && <button type="button" className="link" onClick={() => { setFilters({}); setOffset(0); }}>Clear filters</button>}
        </aside>

        <section className="card results-card">
          <header className="card-head">
            <h2>{search.isLoading ? <Spinner /> : `${total} material${total === 1 ? "" : "s"}`}</h2>
            <div className="card-actions small muted">{search.isFetching && !search.isLoading ? "updating…" : ""}</div>
          </header>
          {search.error ? <p className="notice">{String((search.error as Error).message)}</p> : null}
          {search.data && !search.data.items.length ? (
            <EmptyState title="No material matches">Change the search or filters - or create a custom material, add a
              pure compound from the compound database, or import a file.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="data results catalog-table">
                <thead>{table.getHeaderGroups().map((hg) => (
                  <tr key={hg.id}>{hg.headers.map((h) => {
                    const sortable = h.column.getCanSort() && h.column.id in SORTABLE;
                    const dir = h.column.getIsSorted();
                    return (
                      <th key={h.id} aria-sort={dir ? (dir === "asc" ? "ascending" : "descending") : undefined}>
                        {sortable ? <button type="button" className="link th-sort" onClick={h.column.getToggleSortingHandler()}>
                          {flexRender(h.column.columnDef.header, h.getContext())}{dir === "asc" ? " ▲" : dir === "desc" ? " ▼" : ""}
                        </button> : flexRender(h.column.columnDef.header, h.getContext())}
                      </th>
                    );
                  })}</tr>
                ))}</thead>
                <tbody>{table.getRowModel().rows.map((r) => (
                  <tr key={r.id} className={openId === r.original.id ? "selected" : undefined} tabIndex={0}
                    onClick={() => setOpenId(r.original.id)}
                    onKeyDown={(e) => { if (e.key === "Enter") setOpenId(r.original.id); }}
                    aria-label={`open ${r.original.name}`}>
                    {r.getVisibleCells().map((c) => <td key={c.id}>{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {total > PAGE && (
            <div className="row pager">
              <button type="button" className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
              <span className="muted small">{offset + 1}–{Math.min(offset + PAGE, total)} of {total}</span>
              <button type="button" className="secondary" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Next</button>
            </div>
          )}
        </section>

        {openId && (
          <EntryDetail id={openId} onClose={() => setOpenId(null)} onOpen={setOpenId}
            onEdit={(id) => setDialog({ kind: "edit", id })} onAddToProject={(ids) => addToProject(ids)}
            onChanged={refresh} />
        )}
      </div>

      <SelectionTray onAddToProject={() => addToProject(selection.items.map((x) => x.id))} />

      {dialog?.kind === "new" && <MaterialForm taxonomy={taxonomy.data} onClose={() => setDialog(null)}
        onSaved={(id) => { setDialog(null); void refresh(); setOpenId(id); }} />}
      {dialog?.kind === "edit" && <MaterialForm taxonomy={taxonomy.data} editId={dialog.id} onClose={() => setDialog(null)}
        onSaved={(id) => { setDialog(null); void refresh(); void qc.invalidateQueries({ queryKey: ["catalog-entry", id] }); setOpenId(id); }} />}
      {dialog?.kind === "compound" && <CompoundDialog onClose={() => setDialog(null)}
        onAdded={(id) => { setDialog(null); void refresh(); setOpenId(id); }} />}
      {dialog?.kind === "import" && <ImportDialog onClose={() => setDialog(null)} onImported={() => void refresh()} />}
    </div>
  );
}

function FacetGroup({ name, values, selected, onChange }: {
  name: FacetName; values: { value: string; count: number }[]; selected: string[]; onChange: (v: string[]) => void;
}) {
  const [more, setMore] = useState(false);
  // keep selected values visible even when the current result has none of them
  const merged = [...values, ...selected.filter((s) => !values.some((v) => v.value === s)).map((value) => ({ value, count: 0 }))];
  const shown = more ? merged : merged.slice(0, 8);
  if (!merged.length) return null;
  return (
    <fieldset className="facet">
      <legend>{FACET_LABEL[name]}</legend>
      {shown.map((v) => (
        <label key={v.value} className="check facet-item">
          <input type="checkbox" checked={selected.includes(v.value)}
            onChange={(e) => onChange(e.target.checked ? [...selected, v.value] : selected.filter((x) => x !== v.value))} />
          <span>{name === "origin" ? ORIGIN_LABEL[v.value as keyof typeof ORIGIN_LABEL] ?? v.value : humanize(v.value)}</span>
          <span className="muted small facet-count">{v.count}</span>
        </label>
      ))}
      {merged.length > 8 && <button type="button" className="link small" onClick={() => setMore(!more)}>
        {more ? "fewer" : `all ${merged.length}`}</button>}
    </fieldset>
  );
}

function SectionFilter({ taxonomy, value, onChange }: { taxonomy?: Taxonomy; value?: string; onChange: (v?: string) => void }) {
  if (!taxonomy) return null;
  return (
    <Field label="Refinery section / unit">
      <select value={value ?? ""} onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">any</option>
        {taxonomy.refinery_sections.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
      </select>
    </Field>
  );
}

function PropertyRangeFilter({ value, properties, onChange }: {
  value: CatalogQuery; properties: ReturnType<typeof useApp>["properties"]; onChange: (p: Partial<CatalogQuery>) => void;
}) {
  const def = properties.find((p) => p.id === value.prop);
  const opts = useMemo(() => [...properties].filter((p) => p.dimension !== "dimensionless" || p.group !== "identity")
    .sort((a, b) => a.name.localeCompare(b.name)), [properties]);
  const numOrNull = (s: string) => (s.trim() === "" || !Number.isFinite(Number(s)) ? null : Number(s));
  return (
    <fieldset className="facet">
      <legend>Property range</legend>
      <select value={value.prop ?? ""} aria-label="range property" onChange={(e) => {
        const d = properties.find((p) => p.id === e.target.value);
        onChange({ prop: e.target.value || undefined, prop_unit: d ? (d.display_unit || d.canonical_unit) : undefined });
      }}>
        <option value="">property…</option>
        {opts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      {def && (
        <div className="range-row">
          <input type="number" step="any" placeholder="min" aria-label="minimum" defaultValue={value.prop_min ?? ""}
            onChange={(e) => onChange({ prop_min: numOrNull(e.target.value) })} />
          <input type="number" step="any" placeholder="max" aria-label="maximum" defaultValue={value.prop_max ?? ""}
            onChange={(e) => onChange({ prop_max: numOrNull(e.target.value) })} />
          <select value={value.prop_unit ?? def.canonical_unit} aria-label="range unit"
            onChange={(e) => onChange({ prop_unit: e.target.value })}>
            {def.units.map((u) => <option key={u} value={u}>{unitLabel(u) || "–"}</option>)}
          </select>
        </div>
      )}
      <label className="check"><input type="checkbox" checked={!!value.has_property} disabled={!def}
        onChange={(e) => onChange({ has_property: e.target.checked ? def?.id : undefined })} /> has a value</label>
    </fieldset>
  );
}

function SelectionTray({ onAddToProject }: { onAddToProject: () => void }) {
  const { items, remove, clear } = useSelection();
  if (!items.length) return null;
  const gas = items.filter((x) => x.phase === "gas").length;
  const incomplete = items.filter((x) => x.ready === false).length;
  return (
    <aside className="tray card" aria-label="selected materials">
      <div className="tray-head">
        <strong><Layers size={14} aria-hidden="true" /> {items.length} selected</strong>
        <div className="row wrap">
          <a className="button" href="#/blend?from=selection"><Beaker size={14} aria-hidden="true" /> Blend selected</a>
          <button type="button" className="secondary" onClick={onAddToProject}><PackagePlus size={14} aria-hidden="true" /> Add to project</button>
          <button type="button" className="link" onClick={clear}><Trash2 size={14} aria-hidden="true" /> Clear</button>
        </div>
      </div>
      <ul className="chips">
        {items.map((x) => (
          <li key={x.id} className="chip">
            {x.name} <span className="muted small">{x.phase}</span>
            {x.ready === false && <StatusBadge tone="serious" label="incomplete" />}
            <button type="button" className="link" aria-label={`remove ${x.name}`} onClick={() => remove(x.id)}><X size={12} /></button>
          </li>
        ))}
      </ul>
      {(gas > 0 && gas < items.length) && <p className="small muted">Gas and liquid/solid materials together: give the
        recipe in wt%, mol% or mass amounts (vol% is not a common basis).</p>}
      {incomplete > 0 && <p className="small muted">{incomplete} selected material(s) lack required properties; the blend
        will run but will flag missing values.</p>}
    </aside>
  );
}
