// Material catalog API: types and calls (see docs/06_api_specification.md, "Material catalog").

import { api } from "./client";
import type { FractionsDTO, Issue, MaterialDoc, Quality } from "./types";

export type CompletenessStatus = "known" | "correlated" | "estimated" | "unreliable" | "missing";
export const COMPLETENESS_STATUSES: CompletenessStatus[] = ["known", "correlated", "estimated", "unreliable", "missing"];

export interface HeadlineValue {
  value: number;
  unit: string;
  temperature: number | null;
  quality: Quality;
  entered_value?: number | null;
  entered_unit?: string | null;
}

export interface CompletenessSummary {
  score: number;
  ready: boolean;
  counts: Record<CompletenessStatus, number>;
  missing_required: string[];
  estimated_required: string[];
  profile: string;
  headline?: Record<string, HeadlineValue>;
}

export interface CompletenessRow {
  property_id: string;
  requirement: string;
  level: "required" | "recommended" | "other";
  status: CompletenessStatus;
  alternatives: string[];
  quality?: Quality;
  confidence?: string;
  source?: string;
  curve_type?: string;
}

/** Full report. The API returns the profile as an object here and as an id in summaries. */
export interface CompletenessReportDTO extends Omit<CompletenessSummary, "profile"> {
  material_id: string;
  profile: { id: string; label: string; required: string[]; recommended: string[] };
  rows: CompletenessRow[];
  required_total: number;
  required_met: number;
  issues?: Issue[];
}

export type Origin = "builtin" | "compound_db" | "sample" | "plugin" | "user" | "import" | "assay";

export interface CatalogSummary {
  id: string;
  name: string;
  category: string;
  phase: string;
  product_type: string | null;
  family: string | null;
  origin: Origin;
  pack: string;
  cas: string | null;
  formula: string | null;
  template: boolean;
  read_only: boolean;
  tags: string[];
  sections: string[];
  completeness: CompletenessSummary;
  property_count: number;
  version: number;
  synonyms: string[];
  has_composition: boolean;
  has_distillation: boolean;
  updated_at: string;
}

export interface CatalogDoc extends MaterialDoc {
  product_type?: string | null;
  family?: string | null;
  refinery_sections?: string[];
  cas?: string | null;
  formula?: string | null;
  synonyms?: string[];
  template?: boolean;
  notes?: string;
  references?: string[];
  composition?: { component: string; amount: number }[];
  composition_basis?: "mass" | "volume" | "mole";
  origin?: Origin;
  pack?: string;
}

export interface CatalogDetail extends CatalogSummary {
  data: CatalogDoc;
  completeness_report: CompletenessReportDTO;
  issues: Issue[];
}

export interface Facet {
  value: string;
  count: number;
}

export type FacetName = "category" | "phase" | "product_type" | "family" | "origin";
export const FACETS: FacetName[] = ["category", "phase", "product_type", "family", "origin"];

export interface SearchResult {
  total: number;
  offset: number;
  limit: number;
  items: CatalogSummary[];
  facets: Record<FacetName, Facet[]>;
}

export interface CatalogQuery {
  q?: string;
  category?: string[];
  phase?: string[];
  product_type?: string[];
  family?: string[];
  origin?: string[];
  section?: string;
  has_property?: string;
  prop?: string;
  prop_min?: number | null;
  prop_max?: number | null;
  prop_unit?: string;
  ready?: boolean;
  template?: boolean;
  sort?: string;
  limit?: number;
  offset?: number;
}

export function queryString(q: CatalogQuery): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => p.append(k, String(x)));
    else p.append(k, String(v));
  }
  // a range filter is only meaningful with a property and at least one bound
  if (!q.prop || (q.prop_min == null && q.prop_max == null)) ["prop", "prop_min", "prop_max", "prop_unit"].forEach((k) => p.delete(k));
  return p.toString();
}

export interface Term {
  id: string;
  label: string;
  group: string;
  description: string;
}

export interface Taxonomy {
  categories: string[];
  phases: string[];
  origins: Origin[];
  product_types: Term[];
  refinery_sections: Term[];
  families: Term[];
  profiles: { id: string; label: string; required: string[]; recommended: string[] }[];
  estimators: { id: string; name: string; targets: string[]; requires: string[]; reference: string;
    applies_to: string }[];
}

export interface CompoundHit {
  cas: string;
  name: string;
  formula: string;
  mw: number;
  smiles: string | null;
  synonyms: string[];
  match: string;
}

export interface EstimateDTO {
  property_id: string;
  value: number;
  unit: string;
  temperature: number | null;
  quality: Quality;
  confidence: string;
  uncertainty: number | null;
  method: string;
  reference: string;
  estimator: string;
  inputs: { property_id: string; value: number; unit: string }[];
  notes: string[];
}

export interface PreflightComponent extends CompletenessSummary {
  material_id: string;
  name: string;
  phase: string;
  amount: number;
  unit: string;
  catalog_id: string | null;
  issues: Issue[];
}

export interface PreflightCoverage {
  property_id: string;
  name: string;
  status: "complete" | "partial" | "missing" | "not_applicable";
  have: string[];
  missing: string[];
  phase_scope: string;
  reason: string | null;
}

export interface PreflightMessage {
  code: string;
  message: string;
  material_id?: string;
  properties?: string[];
}

export interface PreflightResult {
  ok: boolean;
  requires_acknowledgement: boolean;
  errors: PreflightMessage[];
  warnings: PreflightMessage[];
  components: PreflightComponent[];
  fractions: FractionsDTO | null;
  coverage: PreflightCoverage[];
}

export interface ImportResult {
  created: string[];
  updated: string[];
  rejected: { id: string; error: string }[];
  issues: Issue[];
}

export interface PseudoResult {
  pseudo_components: { id: string; name: string; data: CatalogDoc; issues: Issue[] }[];
  saved: string[];
}

export interface BlendComponentRef {
  material_id?: string;
  catalog_id?: string;
  material?: MaterialDoc;
  amount: number;
  unit: string;
}

const enc = encodeURIComponent;

export const catalogApi = {
  search: (q: CatalogQuery) => api.get<SearchResult>(`/catalog/materials?${queryString(q)}`),
  get: (id: string) => api.get<CatalogDetail>(`/catalog/materials/${enc(id)}`),
  create: (doc: CatalogDoc & { compute_from_composition?: boolean }) =>
    api.post<CatalogDetail>("/catalog/materials", doc as unknown as Record<string, unknown>),
  update: (id: string, doc: CatalogDoc & { compute_from_composition?: boolean }) =>
    api.put<CatalogDetail>(`/catalog/materials/${enc(id)}`, doc as unknown as Record<string, unknown>),
  remove: (id: string) => api.del(`/catalog/materials/${enc(id)}`),
  duplicate: (id: string, body: { id?: string; name?: string } = {}) =>
    api.post<CatalogDetail>(`/catalog/materials/${enc(id)}/duplicate`, body),
  estimate: (id: string, apply = false) =>
    api.post<{ estimates: EstimateDTO[]; applied: number; completeness: CompletenessReportDTO | null }>(
      `/catalog/materials/${enc(id)}/estimate`, { apply }),
  completeness: (material: CatalogDoc, productType?: string | null) =>
    api.post<CompletenessReportDTO>("/catalog/completeness", { material, product_type: productType ?? null } as never),
  preflight: (components: BlendComponentRef[], projectId?: string | null, normalize = false) =>
    api.post<PreflightResult>("/catalog/preflight", { components, project_id: projectId ?? null, normalize } as never),
  importFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return api.post<ImportResult>("/catalog/import", fd);
  },
  exportUrl: (format: "json" | "csv" | "xlsx", ids?: string[]) =>
    `/api/v1/catalog/export?format=${format}${ids?.length ? `&ids=${enc(ids.join(","))}` : ""}`,
  compounds: (q: string) => api.get<CompoundHit[]>(`/catalog/compounds/search?q=${enc(q)}&limit=25`),
  addCompound: (identifier: string, liquefied = false) =>
    api.post<CatalogDetail>("/catalog/compounds", { identifier, liquefied }),
  pseudo: (body: { catalog_id?: string; material_id?: string; project_id?: string | null; n?: number;
    cut_points_c?: number[] | null; save?: boolean; prefix?: string | null }) =>
    api.post<PseudoResult>("/catalog/pseudo-components", body as never),
  taxonomy: () => api.get<Taxonomy>("/catalog/taxonomy"),
  addToProject: (projectId: string, ids: string[], replace = false) =>
    api.post<{ added: string[]; updated: string[] }>(`/projects/${enc(projectId)}/materials/from-catalog`,
      { catalog_ids: ids, replace }),
  publish: (projectId: string, key: string, body: { catalog_id?: string; product_type?: string } = {}) =>
    api.post<CatalogDetail>(`/projects/${enc(projectId)}/materials/${enc(key)}/publish`, body),
};

export const ORIGIN_LABEL: Record<Origin, string> = {
  builtin: "built-in", compound_db: "compound DB", sample: "sample", plugin: "plugin", user: "custom",
  import: "imported", assay: "assay",
};

export function humanize(id: string | null | undefined): string {
  if (!id) return "—";
  return id.replace(/_/g, " ");
}
