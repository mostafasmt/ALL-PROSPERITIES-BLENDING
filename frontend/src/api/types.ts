// Types mirroring the APB REST API (see docs/06_api_specification.md and /api/docs).

export type Severity = "info" | "warning" | "error" | "critical";
export type Quality = "measured" | "reference" | "calculated" | "correlated" | "simulated" | "estimated" | "assumed";
export type ConfidenceLabel = "high" | "medium" | "low" | "unreliable";

export interface Issue {
  code: string;
  severity: Severity;
  message: string;
  context?: Record<string, unknown>;
}

export interface UncertaintyDTO {
  std: number | null;
  expanded: number | null;
  coverage_factor: number;
  low: number | null;
  high: number | null;
  basis: string;
  /** Some inputs had no stated uncertainty, so the true uncertainty is larger than reported. */
  lower_bound?: boolean;
}

export interface TraceInput {
  label: string;
  value: number | null;
  unit: string | null;
  quality: Quality | null;
  material_id: string | null;
  property_id: string | null;
}

export interface TraceDTO {
  method_id: string;
  method_name: string;
  reference: string | null;
  equation: string | null;
  inputs: TraceInput[];
  parameters: Record<string, unknown>;
  intermediates: Record<string, unknown>;
  children: TraceDTO[];
}

export type ResultStatus = "calculated" | "measured" | "range" | "missing" | "not_blendable" | "error";

export interface PropertyResult {
  key: string;
  property_id: string;
  name: string;
  unit: string;
  value: number | null;
  status: ResultStatus;
  rule_id: string;
  rule_name: string;
  temperature: number | null;
  basis: string | null;
  reference: string;
  equation: string;
  quality: Quality;
  confidence: ConfidenceLabel;
  uncertainty: UncertaintyDTO | null;
  low: number | null;
  high: number | null;
  assumptions: string[];
  issues: Issue[];
  missing_components: string[];
  calculated_value: number | null;
  trace: TraceDTO | null;
}

export interface CurveDTO {
  curve_type: string;
  basis: "volume" | "mass";
  points: [number, number][];
  unit: string;
  pressure_pa: number | null;
  quality: Quality;
  label: string;
  notes: string[];
  /** Percent range backed by data; points outside it are extrapolated (e.g. blended tails). */
  supported_range?: [number, number] | null;
}

export interface FractionsDTO {
  material_ids: string[];
  names: string[];
  mass: number[] | null;
  volume: number[] | null;
  mole: number[] | null;
  amount_class: string;
  total_mass: number | null;
  total_volume: number | null;
  total_moles: number | null;
  issues: Issue[];
  assumptions: string[];
}

export interface Compatibility {
  model: string;
  compatible: boolean | null;
  message: string;
  s_bn_mix?: number;
  i_n_max?: number;
  margin?: number;
}

export interface BlendResultDTO {
  id: string;
  name: string;
  engine_version: string;
  fractions: FractionsDTO;
  properties: PropertyResult[];
  tbp: CurveDTO | null;
  d86: CurveDTO | null;
  issues: Issue[];
  compatibility: Compatibility | null;
  children: BlendResultDTO[];
}

export type SpecStatus = "pass" | "marginal" | "fail" | "unknown";

export interface SpecCheck {
  property_id: string;
  name: string;
  unit: string;
  min: number | null;
  max: number | null;
  value: number | null;
  low: number | null;
  high: number | null;
  expanded_uncertainty: number | null;
  status: SpecStatus;
  margin: number | null;
  message: string;
  temperature: number | null;
  uncertainty_lower_bound?: boolean;
}

export interface SpecReport {
  spec_id: string;
  spec_name: string;
  status: SpecStatus;
  checks: SpecCheck[];
}

export interface BlendCalcResult {
  blend: BlendResultDTO;
  material: MaterialDoc;
  spec_report?: SpecReport;
}

export interface CalcEnvelope<T> {
  calculation_id: string | null;
  kind: string;
  input_hash: string;
  engine_version: string;
  duration_ms: number;
  result: T;
  saved_material?: { key: string; version: number };
}

// ------------------------------------------------------------------ reference data
export interface PropertyDef {
  id: string;
  name: string;
  symbol: string;
  group: string;
  dimension: string;
  canonical_unit: string;
  display_unit: string;
  units: string[];
  default_rule: string;
  alternative_rules: string[];
  description: string;
  standards: string[];
  hard_min: number | null;
  hard_max: number | null;
  typical_min: number | null;
  typical_max: number | null;
  temperature_dependent: boolean;
  reference_temperature: number | null;
  blend_confidence: ConfidenceLabel;
  blend_notes: string[];
  safety_critical: boolean;
  derived_from: string[];
  aliases: string[];
}

export interface UnitEntry {
  unit: string;
  factor: number;
  offset: number;
}

export type UnitsDTO = Record<string, { reference_unit: string; units: UnitEntry[] }>;

export interface SpecLimitDTO {
  property_id: string;
  name: string;
  unit: string;
  min: number | null;
  max: number | null;
  temperature: number | null;
  test_method: string;
  note: string;
}

export interface SpecDTO {
  id: string;
  name: string;
  source: string;
  disclaimer: string;
  limits: SpecLimitDTO[];
}

export interface RuleDTO {
  id: string;
  name: string;
  kind: string;
  basis: string | null;
  reference: string;
  equation: string;
}

export interface ComponentSummary {
  id: string;
  name: string;
  formula: string;
  cas: string;
  mw: number;
  tc: number | null;
  pc: number | null;
  omega: number | null;
  tb: number | null;
  phase_stp: string;
}

export interface LibraryReaction {
  id: string;
  name: string;
  category: string;
  equation: string;
  notes: string;
}

// ------------------------------------------------------------------ projects & materials
export interface ProjectDTO {
  id: string;
  name: string;
  description: string;
  settings: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  material_count?: number;
  scenario_count?: number;
}

export interface PropertyEntry {
  property: string;
  value: number;
  unit?: string | null;
  quality?: Quality;
  confidence?: ConfidenceLabel | null;
  uncertainty?: number | null;
  uncertainty_unit?: string | null;
  temperature?: number | null;
  temperature_unit?: string;
  source?: { kind?: string; reference?: string | null; method?: string | null; detail?: string | null } | null;
  method?: string | null;
  canonical_value?: number;
  canonical_unit?: string;
}

export interface CurveEntry {
  type: string;
  basis?: "volume" | "mass" | null;
  unit?: string;
  points: [number, number][];
  pressure?: number | null;
  pressure_unit?: string;
  quality?: Quality;
}

export interface PropertyCurveEntry {
  property: string;
  basis: "volume" | "mass";
  unit?: string | null;
  points: [number, number][];
  temperature?: number | null;
  quality?: Quality;
}

export interface MaterialDoc {
  id: string;
  name: string;
  category: string;
  phase: string;
  stream_role: string;
  component_id?: string | null;
  description?: string;
  tags?: string[];
  metadata?: Record<string, unknown>;
  properties: PropertyEntry[];
  distillation: CurveEntry[];
  property_curves: PropertyCurveEntry[];
}

export interface MaterialSummary {
  key: string;
  name: string;
  category: string;
  version: number;
  updated_at: string;
  property_count?: number;
  has_distillation?: boolean;
  stream_role?: string;
  phase?: string;
  data?: MaterialDoc;
}

export interface ScenarioDTO {
  id: string;
  name: string;
  kind: string;
  input: Record<string, unknown>;
  last_calculation_id: string | null;
  updated_at: string;
}

export interface CalcSummary {
  id: string;
  project_id: string | null;
  kind: string;
  status: "ok" | "error";
  error: string | null;
  input_hash: string;
  engine_version: string;
  duration_ms: number;
  actor: string;
  created_at: string;
}

export interface AuditEventDTO {
  id: number;
  ts: string;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string;
  project_id: string | null;
  details: Record<string, unknown>;
}

// ------------------------------------------------------------------ recipes
export interface BlendComponentIn {
  material_id?: string;
  /** A material catalog entry, used directly without copying it into the project. */
  catalog_id?: string;
  material?: MaterialDoc;
  amount: number;
  unit: string;
}

export interface BlendRequestBody {
  project_id?: string | null;
  recipe: { id: string; name: string; components: BlendComponentIn[] };
  options?: Record<string, unknown>;
  spec_id?: string | null;
  save_as_material?: boolean;
}
