// Create or edit a custom catalog material: any compound, mixture, stream, feedstock, product, pseudo-component or
// user substance. Only an id, a name, a category and a phase are required - unknown properties are simply left
// out (and can be added or estimated later). Units are restricted to those of each property's dimension.

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useFieldArray, useForm, useWatch, type Resolver } from "react-hook-form";
import { z } from "zod";
import { catalogApi, humanize, type CatalogDoc, type CompletenessReportDTO, type Taxonomy } from "../../api/catalog";
import type { ConfidenceLabel, CurveEntry, PropertyEntry, Quality } from "../../api/types";
import { CatalogPicker, useDebounced } from "../../components/CatalogPicker";
import { CompletenessMeter, CompletenessTable } from "../../components/completeness";
import { Collapsible, Field, Modal, Spinner } from "../../components/ui";
import { unitLabel } from "../../lib/units";
import { useApp } from "../../state/AppContext";

export const QUALITIES = ["measured", "reference", "calculated", "correlated", "simulated", "estimated", "assumed"] as const;
const CONFIDENCES = ["", "high", "medium", "low", "unreliable"] as const;
const PHASES = ["liquid", "gas", "solid", "multiphase", "unknown"] as const;
export const CURVE_TYPES = ["TBP", "D2892", "D5236", "D5177", "D86", "D1160", "D2887", "D7169"];
const BASIS_UNIT = { mass: "wt%", volume: "vol%", mole: "mol%" } as const;

/** CAS registry number: format and check digit. */
export function validCas(cas: string): boolean {
  if (!/^\d{2,7}-\d{2}-\d$/.test(cas)) return false;
  const digits = cas.replace(/-/g, "");
  const body = digits.slice(0, -1).split("").reverse();
  const sum = body.reduce((s, d, i) => s + (i + 1) * Number(d), 0);
  return sum % 10 === Number(digits[digits.length - 1]);
}

const numOrBlank = (msg = "must be a number") => z.string().refine((v) => v.trim() === "" || Number.isFinite(Number(v)), msg);

const propertyRow = z.object({
  property: z.string().min(1, "choose a property"),
  value: numOrBlank(),
  unit: z.string(),
  temperature: numOrBlank("temperature must be a number"),
  quality: z.enum(QUALITIES),
  confidence: z.enum(CONFIDENCES),
  uncertainty: numOrBlank("uncertainty must be a number").refine((v) => v.trim() === "" || Number(v) >= 0, "uncertainty must be ≥ 0"),
  uncertainty_unit: z.string(),
  source: z.string().max(256),
  source_kind: z.string(),
  method: z.string().max(128),
});

export const materialSchema = z.object({
  id: z.string().min(1, "required").max(128).regex(/^[A-Za-z0-9_.:-]+$/, "letters, digits and _ . : - only"),
  name: z.string().trim().min(1, "required").max(256),
  category: z.string().min(1),
  phase: z.enum(PHASES),
  product_type: z.string().max(64),
  family: z.string().max(64),
  cas: z.string().trim().refine((v) => v === "" || validCas(v), "invalid CAS number (format or check digit)"),
  formula: z.string().max(64),
  synonyms: z.string().max(2000),
  refinery_sections: z.array(z.string()),
  description: z.string().max(4000),
  notes: z.string().max(4000),
  references: z.string().max(8000),
  properties: z.array(propertyRow).max(500),
  composition: z.array(z.object({ component: z.string().min(1), name: z.string(),
    amount: numOrBlank().refine((v) => v.trim() !== "" && Number(v) >= 0, "amount ≥ 0 required") })).max(200),
  composition_basis: z.enum(["mass", "volume", "mole"]),
  compute_from_composition: z.boolean(),
  curves: z.array(z.object({ type: z.string(), basis: z.enum(["volume", "mass"]), unit: z.enum(["degC", "degF", "K"]),
    points: z.string().refine((s) => parsePoints(s).length >= 2 || s.trim() === "", "at least two 'percent, temperature' lines") })).max(10),
}).superRefine((v, ctx) => {
  const total = v.composition.reduce((s, c) => s + (Number(c.amount) || 0), 0);
  if (total > 100.5) ctx.addIssue({ code: "custom", path: ["composition"], message: `composition sums to ${total.toFixed(3)} % (> 100 %)` });
  const seen = new Set<string>();
  v.composition.forEach((c, i) => {
    if (seen.has(c.component)) ctx.addIssue({ code: "custom", path: ["composition", i, "component"], message: "listed twice" });
    seen.add(c.component);
  });
  if (v.composition.some((c) => c.component === v.id)) {
    ctx.addIssue({ code: "custom", path: ["composition"], message: "a material cannot contain itself" });
  }
});

export type FormValues = z.infer<typeof materialSchema>;

export function parsePoints(s: string): [number, number][] {
  return s.split(/\n+/).map((l) => l.split(/[,;\t ]+/).filter(Boolean).map(Number))
    .filter((p) => p.length >= 2 && Number.isFinite(p[0]) && Number.isFinite(p[1])).map((p) => [p[0], p[1]] as [number, number]);
}

const list = (s: string, sep: RegExp) => s.split(sep).map((x) => x.trim()).filter(Boolean);

export function blankValues(): FormValues {
  return { id: "", name: "", category: "blendstock", phase: "liquid", product_type: "", family: "", cas: "", formula: "",
    synonyms: "", refinery_sections: [], description: "", notes: "", references: "", properties: [], composition: [],
    composition_basis: "mass", compute_from_composition: true, curves: [] };
}

export function toValues(d: CatalogDoc): FormValues {
  return {
    id: d.id, name: d.name, category: d.category, phase: (d.phase as FormValues["phase"]) ?? "liquid",
    product_type: d.product_type ?? "", family: d.family ?? "", cas: d.cas ?? "", formula: d.formula ?? "",
    synonyms: (d.synonyms ?? []).join(", "), refinery_sections: d.refinery_sections ?? [], description: d.description ?? "",
    notes: d.notes ?? "", references: (d.references ?? []).join("\n"),
    properties: d.properties.map((p) => ({ property: p.property, value: String(p.value), unit: p.unit ?? "",
      temperature: p.temperature == null ? "" : String(p.temperature), quality: (p.quality ?? "measured") as Quality,
      confidence: (p.confidence ?? "") as FormValues["properties"][number]["confidence"],
      uncertainty: p.uncertainty == null ? "" : String(p.uncertainty), uncertainty_unit: p.uncertainty_unit ?? p.unit ?? "",
      source: p.source?.reference ?? "", source_kind: p.source?.kind ?? "user", method: p.source?.method ?? p.method ?? "" })),
    composition: (d.composition ?? []).map((c) => ({ component: c.component, name: c.component, amount: String(c.amount) })),
    composition_basis: d.composition_basis ?? "mass", compute_from_composition: true,
    curves: d.distillation.map((c) => ({ type: c.type, basis: (c.basis ?? "volume") as "volume" | "mass",
      unit: (c.unit ?? "degC") as "degC" | "degF" | "K", points: c.points.map(([a, b]) => `${a}, ${b}`).join("\n") })),
  };
}

/** Form values -> catalog document. Blank values are unknown properties and are not sent. */
export function toDoc(v: FormValues, base?: CatalogDoc): CatalogDoc & { compute_from_composition: boolean } {
  const properties: PropertyEntry[] = v.properties.filter((p) => p.value.trim() !== "").map((p) => ({
    property: p.property, value: Number(p.value), unit: p.unit || null, quality: p.quality,
    ...(p.confidence ? { confidence: p.confidence as ConfidenceLabel } : {}),
    ...(p.temperature.trim() !== "" ? { temperature: Number(p.temperature), temperature_unit: "degC" } : {}),
    ...(p.uncertainty.trim() !== "" ? { uncertainty: Number(p.uncertainty), uncertainty_unit: p.uncertainty_unit || p.unit || null } : {}),
    source: { kind: p.source_kind || "user", reference: p.source || null, method: p.method || null },
  }));
  const distillation: CurveEntry[] = v.curves.filter((c) => parsePoints(c.points).length >= 2)
    .map((c) => ({ type: c.type, basis: c.basis, unit: c.unit, points: parsePoints(c.points), quality: "measured" as Quality }));
  return {
    ...(base ?? {}),
    id: v.id, name: v.name.trim(), category: v.category, phase: v.phase, stream_role: base?.stream_role ?? "unspecified",
    product_type: v.product_type || null, family: v.family || null, cas: v.cas.trim() || null, formula: v.formula || null,
    synonyms: list(v.synonyms, /[,;]/), refinery_sections: v.refinery_sections, description: v.description,
    notes: v.notes, references: list(v.references, /\n+/), tags: base?.tags ?? [],
    properties, distillation, property_curves: base?.property_curves ?? [],
    composition: v.composition.map((c) => ({ component: c.component, amount: Number(c.amount) })),
    composition_basis: v.composition_basis, compute_from_composition: v.compute_from_composition,
  };
}

export function MaterialForm({ taxonomy, editId, onClose, onSaved }: {
  taxonomy?: Taxonomy; editId?: string; onClose: () => void; onSaved: (id: string) => void;
}) {
  const { properties, propertyById, handleError, notify } = useApp();
  const existing = useQuery({ queryKey: ["catalog-entry", editId], queryFn: () => catalogApi.get(editId!), enabled: !!editId });
  const form = useForm<FormValues>({ resolver: zodResolver(materialSchema) as Resolver<FormValues>, defaultValues: blankValues(),
    mode: "onBlur" });
  const { register, control, handleSubmit, formState: { errors, isSubmitting }, reset, setValue, getValues } = form;
  const props = useFieldArray({ control, name: "properties" });
  const comp = useFieldArray({ control, name: "composition" });
  const curves = useFieldArray({ control, name: "curves" });
  const [adding, setAdding] = useState("");
  useEffect(() => {
    if (existing.data) reset(toValues(existing.data.data));
  }, [existing.data, reset]);

  const watched = useWatch({ control });
  const draft = useDebounced(JSON.stringify(watched), 600);
  const [report, setReport] = useState<CompletenessReportDTO | null>(null);
  useEffect(() => {
    const v = JSON.parse(draft) as FormValues;
    if (!v.id || !v.name || !materialSchema.safeParse(v).success) return;
    let live = true;
    catalogApi.completeness(toDoc(v), v.product_type || null).then((r) => live && setReport(r)).catch(() => undefined);
    return () => { live = false; };
  }, [draft]);

  const options = useMemo(() => [...properties].sort((a, b) => a.name.localeCompare(b.name)), [properties]);
  const addProperty = (pid: string) => {
    const def = propertyById[pid];
    if (!def) return;
    props.append({ property: def.id, value: "", unit: def.display_unit || def.canonical_unit,
      temperature: def.temperature_dependent && def.reference_temperature ? String(def.reference_temperature - 273.15) : "",
      quality: "measured", confidence: "", uncertainty: "", uncertainty_unit: def.display_unit || def.canonical_unit,
      source: "", source_kind: "user", method: "" });
    setAdding("");
  };
  const addMissing = () => {
    const have = new Set(getValues("properties").map((p) => p.property));
    report?.rows.filter((r) => r.status === "missing" && r.property_id !== "distillation" && !have.has(r.property_id))
      .forEach((r) => addProperty(r.property_id));
  };

  const submit = handleSubmit(async (v) => {
    try {
      const doc = toDoc(v, existing.data?.data);
      const saved = editId ? await catalogApi.update(editId, doc) : await catalogApi.create(doc);
      notify(`${editId ? "Updated" : "Created"} “${saved.name}”`, "success");
      onSaved(saved.id);
    } catch (e) {
      handleError(e);
    }
  });

  if (editId && existing.isLoading) return <Modal title="Edit material" onClose={onClose}><Spinner /></Modal>;
  const basis = watched.composition_basis ?? "mass";
  const compTotal = (watched.composition ?? []).reduce((s, c) => s + (Number(c?.amount) || 0), 0);
  const err = (m?: { message?: string }) => (m?.message ? <span className="field-error" role="alert">{m.message}</span> : null);

  return (
    <Modal title={editId ? `Edit ${existing.data?.name ?? editId}` : "New custom material"} onClose={onClose} wide>
      <form onSubmit={submit} noValidate>
        <div className="form-grid">
          <Field label="ID (unique)"><input {...register("id")} disabled={!!editId} placeholder="e.g. my_kero_blend" />{err(errors.id)}</Field>
          <Field label="Name"><input {...register("name")} placeholder="e.g. Kerosene, tank 12" />{err(errors.name)}</Field>
          <Field label="Category"><select {...register("category")}>
            {(taxonomy?.categories ?? ["blendstock"]).map((c) => <option key={c} value={c}>{humanize(c)}</option>)}</select></Field>
          <Field label="Phase (at 15 °C, 1 atm)"><select {...register("phase")}>
            {PHASES.map((p) => <option key={p}>{p}</option>)}</select></Field>
          <Field label="Product type" hint="selects the completeness profile"><select {...register("product_type")}>
            <option value="">—</option>
            {(taxonomy?.product_types ?? []).map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</select></Field>
          <Field label="Chemical family"><select {...register("family")}>
            <option value="">—</option>
            {(taxonomy?.families ?? []).map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</select></Field>
          <Field label="CAS number"><input {...register("cas")} placeholder="e.g. 7783-06-4" />{err(errors.cas)}</Field>
          <Field label="Formula"><input {...register("formula")} placeholder="e.g. C7H8" /></Field>
        </div>
        <Field label="Synonyms (comma separated)"><input {...register("synonyms")} /></Field>
        <Field label="Description"><textarea rows={2} {...register("description")} /></Field>
        <Collapsible title="Refinery sections, notes and references">
          <fieldset className="facet sections">
            <legend>Refinery sections</legend>
            {(taxonomy?.refinery_sections ?? []).map((s) => (
              <label key={s.id} className="check"><input type="checkbox" value={s.id} {...register("refinery_sections")} />{s.label}</label>
            ))}
          </fieldset>
          <Field label="Notes"><textarea rows={2} {...register("notes")} /></Field>
          <Field label="References (one per line)"><textarea rows={2} {...register("references")} /></Field>
        </Collapsible>

        <h3>Properties</h3>
        <p className="small muted">Leave a value blank if it is unknown - it is not stored. Values keep the unit you
          enter; quality, confidence, uncertainty (1σ, in the value's unit) and source travel with every number.</p>
        <div className="table-wrap">
          <table className="data edit">
            <thead><tr><th>Property</th><th>Value</th><th>Unit</th><th>@ T [°C]</th><th>Quality</th><th>Confidence</th>
              <th>± u</th><th>Source / method</th><th /></tr></thead>
            <tbody>{props.fields.map((f, i) => {
              const def = propertyById[f.property];
              const e = errors.properties?.[i];
              return (
                <tr key={f.id}>
                  <td title={def?.description}>{def?.name ?? f.property}</td>
                  <td><input type="text" inputMode="decimal" {...register(`properties.${i}.value`)} aria-label={`${def?.name ?? f.property} value`} />{err(e?.value)}</td>
                  <td><select {...register(`properties.${i}.unit`)} aria-label="unit">
                    {Array.from(new Set([f.unit, ...(def?.units ?? [])])).filter((u) => u !== undefined)
                      .map((u) => <option key={u} value={u}>{unitLabel(u) || "–"}</option>)}</select></td>
                  <td>{def?.temperature_dependent
                    ? <><input type="text" inputMode="decimal" className="narrow" {...register(`properties.${i}.temperature`)} aria-label="temperature" />{err(e?.temperature)}</>
                    : <span className="muted">—</span>}</td>
                  <td><select {...register(`properties.${i}.quality`)} aria-label="quality">{QUALITIES.map((q) => <option key={q}>{q}</option>)}</select></td>
                  <td><select {...register(`properties.${i}.confidence`)} aria-label="confidence">
                    {CONFIDENCES.map((c) => <option key={c} value={c}>{c || "auto"}</option>)}</select></td>
                  <td><input type="text" inputMode="decimal" className="narrow" aria-label="uncertainty"
                    {...register(`properties.${i}.uncertainty`, { onChange: () =>
                      setValue(`properties.${i}.uncertainty_unit`, getValues(`properties.${i}.unit`)) })} />{err(e?.uncertainty)}</td>
                  <td><input {...register(`properties.${i}.source`)} placeholder="LIMS id, report, ASTM method" aria-label="source" /></td>
                  <td><button type="button" className="link" onClick={() => props.remove(i)} aria-label="remove property">✕</button></td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
        <div className="row wrap">
          <select value={adding} onChange={(e) => addProperty(e.target.value)} aria-label="add property">
            <option value="">Add property…</option>
            {options.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.group})</option>)}
          </select>
          {report && report.rows.some((r) => r.status === "missing" && r.property_id !== "distillation") &&
            <button type="button" className="secondary" onClick={addMissing}>Add rows for missing required/recommended</button>}
        </div>

        <h3>Composition (mixtures)</h3>
        <p className="small muted">A mixture may be defined by any catalog entries - compounds, petroleum products,
          gases, custom materials. Its properties are calculated with the blending engine when saved.</p>
        <div className="row wrap">
          <Field label="Basis"><select {...register("composition_basis")}>
            <option value="mass">wt%</option><option value="volume">vol%</option><option value="mole">mol%</option></select></Field>
          <label className="check"><input type="checkbox" {...register("compute_from_composition")} /> calculate properties from the composition</label>
        </div>
        {comp.fields.length > 0 && (
          <table className="data edit compact">
            <thead><tr><th>Component</th><th>Amount [{BASIS_UNIT[basis]}]</th><th /></tr></thead>
            <tbody>{comp.fields.map((f, i) => (
              <tr key={f.id}><td>{f.name} <code className="small">{f.component}</code>{err(errors.composition?.[i]?.component)}</td>
                <td><input type="text" inputMode="decimal" {...register(`composition.${i}.amount`)} aria-label={`${f.name} amount`} />
                  {err(errors.composition?.[i]?.amount)}</td>
                <td><button type="button" className="link" onClick={() => comp.remove(i)} aria-label="remove component">✕</button></td></tr>
            ))}</tbody>
            <tfoot><tr><td className="num">Σ</td><td className={compTotal > 100.5 ? "num warn" : "num"}>{compTotal.toFixed(3)} %</td><td /></tr></tfoot>
          </table>
        )}
        {err(errors.composition?.root ?? (errors.composition as { message?: string } | undefined))}
        <CatalogPicker placeholder="Add a component from the catalog…" exclude={comp.fields.map((f) => f.component)}
          onPick={(e) => comp.append({ component: e.id, name: e.name, amount: "" })} />

        <h3>Distillation</h3>
        {curves.fields.map((f, i) => (
          <div key={f.id} className="curve-editor">
            <div className="form-grid">
              <Field label="Test method"><select {...register(`curves.${i}.type`)}>{CURVE_TYPES.map((c) => <option key={c}>{c}</option>)}</select></Field>
              <Field label="Basis"><select {...register(`curves.${i}.basis`)}><option value="volume">volume</option><option value="mass">mass</option></select></Field>
              <Field label="Unit"><select {...register(`curves.${i}.unit`)}>{["degC", "degF", "K"].map((u) => <option key={u} value={u}>{unitLabel(u)}</option>)}</select></Field>
            </div>
            <Field label="Points: percent, temperature (one per line)"><textarea rows={5} {...register(`curves.${i}.points`)} />{err(errors.curves?.[i]?.points)}</Field>
            <button type="button" className="link" onClick={() => curves.remove(i)}>Remove curve</button>
          </div>
        ))}
        <button type="button" className="secondary" onClick={() => curves.append({ type: "D86", basis: "volume", unit: "degC", points: "" })}>Add curve</button>

        <h3>Completeness</h3>
        {report ? <><CompletenessMeter summary={report} />
          <Collapsible title="Details"><CompletenessTable report={report} /></Collapsible></>
          : <p className="muted small">Shown once the id and name are valid.</p>}
        {report && !report.ready && <p className="notice small">Required properties are missing. You can still save; calculations
          using this material will flag the missing values (and the blend preflight asks for confirmation).</p>}

        <div className="row form-actions">
          <button type="submit" disabled={isSubmitting}>{isSubmitting ? <Spinner /> : editId ? "Save changes" : "Create material"}</button>
          <button type="button" className="secondary" onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>
  );
}
