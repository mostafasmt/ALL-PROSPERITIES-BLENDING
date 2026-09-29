"""Pydantic request models. Every list is length-limited and every string length-bounded
to protect the service from oversized or malformed input (input sanitisation)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:\-]+$")
Name = Field(min_length=1, max_length=256)
Unit = Field(default=None, max_length=64)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Lenient(BaseModel):
    """Material documents may carry read-only fields (canonical values, confidence labels) from
    previous responses; unknown keys are ignored rather than rejected."""

    model_config = ConfigDict(extra="ignore")


# ------------------------------------------------------------------------------ materials
class SourceIn(Lenient):
    kind: str = Field("user", max_length=32)
    reference: str | None = Field(None, max_length=256)
    method: str | None = Field(None, max_length=128)
    detail: str | None = Field(None, max_length=256)


class PropertyIn(Lenient):
    property: str = Field(min_length=1, max_length=128)
    value: float = Field(allow_inf_nan=False)
    unit: str | None = Unit
    quality: Literal["measured", "reference", "calculated", "correlated", "simulated", "estimated",
                     "assumed"] = "measured"
    confidence: Literal["high", "medium", "low", "unreliable"] | None = None
    uncertainty: float | None = Field(None, ge=0, allow_inf_nan=False)
    uncertainty_unit: str | None = Unit
    uncertainty_is_relative: bool = False
    temperature: float | None = Field(None, allow_inf_nan=False)
    temperature_unit: str = Field("degC", max_length=16)
    pressure: float | None = Field(None, allow_inf_nan=False)
    pressure_unit: str = Field("kPa", max_length=16)
    source: SourceIn | None = None
    method: str | None = Field(None, max_length=128)


class CurveIn(Lenient):
    type: Literal["TBP", "D2892", "D5236", "D5177", "D86", "D1160", "D2887", "D7169"]
    basis: Literal["volume", "mass"] | None = None
    unit: str = Field("degC", max_length=16)
    points: list[tuple[float, float]] = Field(min_length=2, max_length=500)
    pressure: float | None = Field(None, gt=0)
    pressure_unit: str = Field("mmHg", max_length=16)
    quality: Literal["measured", "reference", "calculated", "correlated", "simulated", "estimated",
                     "assumed"] = "measured"
    source: SourceIn | None = None


class PropertyCurveIn(Lenient):
    property: str = Field(min_length=1, max_length=128)
    basis: Literal["volume", "mass"] = "volume"
    unit: str | None = Unit
    points: list[tuple[float, float]] = Field(min_length=1, max_length=500)
    temperature: float | None = None
    temperature_unit: str = Field("degC", max_length=16)
    quality: Literal["measured", "reference", "calculated", "correlated", "simulated", "estimated",
                     "assumed"] = "measured"
    source: SourceIn | None = None


class CompositionItemIn(Lenient):
    component: str = Field(min_length=1, max_length=128)
    amount: float = Field(ge=0, allow_inf_nan=False)


class MaterialIn(Lenient):
    id: str = Id
    name: str = Name
    category: str = Field("mixture", max_length=32)
    phase: Literal["gas", "liquid", "solid", "multiphase", "unknown"] = "liquid"
    stream_role: str = Field("unspecified", max_length=32)
    component_id: str | None = Field(None, max_length=64)
    description: str = Field("", max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=50)
    metadata: dict[str, Any] = Field(default_factory=dict)
    properties: list[PropertyIn] = Field(default_factory=list, max_length=2000)
    distillation: list[CurveIn] = Field(default_factory=list, max_length=20)
    property_curves: list[PropertyCurveIn] = Field(default_factory=list, max_length=100)
    composition: list[CompositionItemIn] = Field(default_factory=list, max_length=200)
    composition_basis: Literal["mass", "volume", "mole"] = "mole"


# ------------------------------------------------------------------------------ blending
class BlendOptionsIn(Strict):
    properties: list[str] | None = Field(None, max_length=300)
    rule_overrides: dict[str, str] = Field(default_factory=dict)
    temperatures_c: dict[str, list[float]] = Field(default_factory=dict)
    missing_data: Literal["range", "skip"] = "range"
    uncertainty: Literal["none", "linear", "monte_carlo"] = "linear"
    mc_samples: int = Field(2000, ge=100, le=20000)
    seed: int = 12345
    interaction_coefficients: dict[str, dict[str, float]] = Field(default_factory=dict)
    apply_shrinkage: bool = False
    blend_distillation: bool = True
    measured: list[PropertyIn] = Field(default_factory=list, max_length=200)
    normalize: bool = False
    d86_method: Literal["daubert_1994", "riazi_daubert_1986"] = "daubert_1994"
    max_missing_share_for_range: float = Field(0.5, ge=0.0, le=1.0)


class BlendComponentIn(Strict):
    material_id: str | None = Field(None, max_length=128)
    catalog_id: str | None = Field(None, max_length=128)
    material: MaterialIn | None = None
    recipe: BlendRecipeIn | None = None
    amount: float = Field(ge=0, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def exactly_one_source(self) -> BlendComponentIn:
        n = sum(x is not None for x in (self.material_id, self.catalog_id, self.material, self.recipe))
        if n != 1:
            raise ValueError("give exactly one of material_id, catalog_id, material or recipe")
        return self


class BlendRecipeIn(Strict):
    id: str = Id
    name: str = Name
    components: list[BlendComponentIn] = Field(min_length=1, max_length=100)
    category: str = Field("blend", max_length=32)


class SpecLimitIn(Strict):
    property_id: str = Field(min_length=1, max_length=128)
    min: float | None = Field(None, allow_inf_nan=False)
    max: float | None = Field(None, allow_inf_nan=False)
    unit: str | None = Unit
    temperature_c: float | None = None
    test_method: str = Field("", max_length=128)
    note: str = Field("", max_length=256)


class SpecIn(Strict):
    id: str = Id
    name: str = Name
    limits: list[SpecLimitIn] = Field(min_length=1, max_length=100)


class BlendRequest(Strict):
    project_id: str | None = Field(None, max_length=32)
    recipe: BlendRecipeIn
    options: BlendOptionsIn = Field(default_factory=BlendOptionsIn)
    spec_id: str | None = Field(None, max_length=64)
    spec: SpecIn | None = None
    save_as_material: bool = False


class OptComponentIn(Strict):
    material_id: str | None = Field(None, max_length=128)
    catalog_id: str | None = Field(None, max_length=128)
    material: MaterialIn | None = None
    cost: float = Field(0.0, allow_inf_nan=False)
    min_amount: float = Field(0.0, ge=0)
    max_amount: float | None = Field(None, ge=0)


class OptimizeRequest(Strict):
    project_id: str | None = Field(None, max_length=32)
    name: str = Field("optimised blend", max_length=200)
    components: list[OptComponentIn] = Field(min_length=1, max_length=100)
    constraints: list[SpecLimitIn] = Field(default_factory=list, max_length=100)
    spec_id: str | None = Field(None, max_length=64)
    basis: Literal["volume", "mass", "mole"] = "volume"
    total_amount: float = Field(1.0, gt=0)


# ------------------------------------------------------------------------------ distillation
class ConvertCurveRequest(Strict):
    curve: CurveIn
    target: Literal["TBP", "D86"] = "TBP"
    method: Literal["daubert_1994", "riazi_daubert_1986"] = "daubert_1994"


class InterpolateRequest(Strict):
    curve: CurveIn
    percents: list[float] = Field(default_factory=lambda: [0, 5, 10, 20, 30, 50, 70, 80, 90, 95, 100],
                                  max_length=200)
    reconcile: bool = False
    smooth: bool = False


class CutIn(Strict):
    name: str = Field(min_length=1, max_length=64)
    start_c: float | None = None
    end_c: float | None = None


class CutsRequest(Strict):
    project_id: str | None = Field(None, max_length=32)
    material_id: str | None = Field(None, max_length=128)
    catalog_id: str | None = Field(None, max_length=128)
    material: MaterialIn | None = None
    cuts: list[CutIn] | None = Field(None, max_length=40)
    preset: Literal["atmospheric", "full_range"] | None = "full_range"
    step_k: float = Field(5.0, ge=1.0, le=50.0)
    d86_method: Literal["daubert_1994", "riazi_daubert_1986"] = "daubert_1994"


# ------------------------------------------------------------------------------ thermo
class StateIn(Strict):
    components: list[str] = Field(min_length=1, max_length=30)
    composition: list[float] = Field(min_length=1, max_length=30)
    temperature: float
    temperature_unit: str = Field("degC", max_length=16)
    pressure: float = Field(gt=0)
    pressure_unit: str = Field("kPa", max_length=16)
    model: Literal["PR", "SRK"] = "PR"
    kij: list[list[float]] | None = None


class PsatRequest(Strict):
    component: str = Field(min_length=1, max_length=64)
    temperature: float
    temperature_unit: str = Field("degC", max_length=16)
    model: Literal["PR", "SRK"] = "PR"


# ------------------------------------------------------------------------------ reactions
class EquationRequest(Strict):
    equation: str = Field(min_length=3, max_length=500)
    temperatures_k: list[float] = Field(default_factory=lambda: [298.15, 500.0, 700.0, 1000.0], max_length=50)


class BalanceEqRequest(Strict):
    reactants: list[str] = Field(min_length=1, max_length=20)
    products: list[str] = Field(min_length=1, max_length=20)
    reversible: bool = False


class ReactionSpecIn(Strict):
    equation: str = Field(min_length=3, max_length=500)
    conversion: float | None = Field(None, ge=0, le=1)
    key_species: str | None = Field(None, max_length=64)
    extent: float | None = Field(None, ge=0)


class ConversionReactorRequest(Strict):
    inlet: dict[str, float]
    reactions: list[ReactionSpecIn] = Field(min_length=1, max_length=50)
    mode: Literal["sequential", "parallel"] = "sequential"
    t_in_k: float | None = Field(None, gt=0)
    t_out_k: float | None = Field(None, gt=0)


class EquilibriumRequest(Strict):
    inlet: dict[str, float]
    equations: list[str] = Field(min_length=1, max_length=10)
    temperature_k: float = Field(gt=0)
    pressure_kpa: float = Field(gt=0)
    k_override: list[float | None] | None = None


class RateLawIn(Strict):
    equation: str = Field(min_length=3, max_length=500)
    k0: float = Field(gt=0)
    ea_kj_mol: float = Field(ge=0)
    orders: dict[str, float] | None = None
    reversible: bool = False


class KineticRequest(Strict):
    inlet: dict[str, float]
    laws: list[RateLawIn] = Field(min_length=1, max_length=20)
    reactor: Literal["pfr", "batch"] = "pfr"
    temperature_k: float = Field(gt=0)
    pressure_kpa: float = Field(101.325, gt=0)
    volume_m3: float = Field(gt=0)
    phase: Literal["gas", "liquid"] = "gas"
    volumetric_flow_m3_h: float | None = Field(None, gt=0)
    residence_time_h: float | None = Field(None, gt=0)
    deactivation: Literal["none", "exponential", "hyperbolic"] = "none"
    kd: float = Field(0.0, ge=0)
    time_on_stream_h: float = Field(0.0, ge=0)


class HDSRequest(Strict):
    feed_mass_flow: float = Field(gt=0, description="kg/h")
    feed_sulfur_wt: float = Field(ge=0, le=10)
    feed_density: float = Field(gt=0, description="kg/m3 at 15 °C")
    lhsv: float = Field(gt=0, description="1/h")
    temperature_c: float
    k0: float = Field(gt=0)
    ea_kj_mol: float = Field(ge=0)
    order: float = Field(1.0, gt=0)
    activity: float = Field(1.0, gt=0, le=1)
    h2_partial_pressure_bar: float | None = Field(None, gt=0)
    h2_order: float = 0.0
    feed_nitrogen_wt: float = Field(0.0, ge=0, le=5)
    k0_hdn: float | None = Field(None, gt=0)
    ea_hdn_kj_mol: float | None = Field(None, ge=0)
    h2_per_s: float = Field(2.0, gt=0)
    h2_per_n: float = Field(3.0, gt=0)
    olefin_saturation_h2: float = Field(0.0, ge=0)
    aromatic_saturation_h2: float = Field(0.0, ge=0)
    heat_kj_per_mol_h2: float | None = None


# ------------------------------------------------------------------------------ refinery balance
class NodeIn(Strict):
    id: str = Id
    name: str = Name
    type: Literal["receipt", "dispatch", "unit", "tank", "blender", "mixer", "splitter", "header", "flare",
                  "combustion", "loss", "utility"]
    inventory_change: float | None = None
    inventory_std: float | None = Field(None, gt=0)


class StreamIn(Strict):
    id: str = Id
    name: str = Name
    source: str = Id
    target: str = Id
    role: str = Field("intermediate", max_length=32)
    mass_flow: float | None = Field(None, allow_inf_nan=False)
    std: float | None = Field(None, gt=0)
    material_id: str | None = Field(None, max_length=128)
    composition: dict[str, float] = Field(default_factory=dict)


class NetworkIn(Strict):
    name: str = Field("refinery", max_length=200)
    nodes: list[NodeIn] = Field(min_length=1, max_length=500)
    streams: list[StreamIn] = Field(min_length=1, max_length=2000)


class BalanceRequest(Strict):
    project_id: str | None = Field(None, max_length=32)
    network: NetworkIn
    reconcile: bool = True
    tolerance_pct: float = Field(0.5, gt=0, le=100)
    default_rel_std: float = Field(0.01, gt=0, le=1)
    alpha: float = Field(0.05, gt=0, lt=0.5)


# ------------------------------------------------------------------------------ projects & misc
class ProjectIn(Strict):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    settings: dict[str, Any] = Field(default_factory=dict)


class ScenarioIn(Strict):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["blend", "optimize", "cuts", "balance", "reaction", "thermo"]
    input: dict[str, Any]


class ConvertUnitRequest(Strict):
    value: float = Field(allow_inf_nan=False)
    from_unit: str = Field(min_length=1, max_length=64)
    to_unit: str = Field(min_length=1, max_length=64)
    difference: bool = False


class ExportSheet(Strict):
    columns: list[str] = Field(max_length=200)
    rows: list[dict[str, Any]] = Field(max_length=100000)


class ExportRequest(Strict):
    format: Literal["xlsx", "csv"] = "xlsx"
    filename: str = Field("apb-export", max_length=100, pattern=r"^[A-Za-z0-9_.\-]+$")
    sheets: dict[str, ExportSheet] = Field(min_length=1, max_length=20)


# ------------------------------------------------------------------------------ material catalog
class CatalogMaterialIn(MaterialIn):
    """A material document plus catalog metadata (see apb.catalog.entry)."""

    product_type: str | None = Field(None, max_length=64)
    family: str | None = Field(None, max_length=64)
    refinery_sections: list[str] = Field(default_factory=list, max_length=30)
    cas: str | None = Field(None, max_length=16)
    formula: str | None = Field(None, max_length=64)
    synonyms: list[str] = Field(default_factory=list, max_length=50)
    template: bool = False
    notes: str = Field("", max_length=4000)
    references: list[str] = Field(default_factory=list, max_length=50)
    compute_from_composition: bool = True


class DuplicateIn(Strict):
    id: str | None = Field(None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:\-]+$")
    name: str | None = Field(None, min_length=1, max_length=256)


class EstimateIn(Strict):
    apply: bool = False
    targets: list[str] | None = Field(None, max_length=100)


class CompletenessIn(Strict):
    material: CatalogMaterialIn
    product_type: str | None = Field(None, max_length=64)


class CompoundAddIn(Strict):
    identifier: str = Field(min_length=2, max_length=128)
    liquefied: bool = False
    id: str | None = Field(None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:\-]+$")
    name: str | None = Field(None, min_length=1, max_length=256)


class PseudoIn(Strict):
    project_id: str | None = Field(None, max_length=32)
    material_id: str | None = Field(None, max_length=128)
    catalog_id: str | None = Field(None, max_length=128)
    material: MaterialIn | None = None
    n: int = Field(8, ge=2, le=50)
    cut_points_c: list[float] | None = Field(None, max_length=49)
    save: bool = False
    prefix: str | None = Field(None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:\-]+$")


class FromCatalogIn(Strict):
    catalog_ids: list[str] = Field(min_length=1, max_length=100)
    replace: bool = False


class PreflightIn(Strict):
    project_id: str | None = Field(None, max_length=32)
    components: list[BlendComponentIn] = Field(min_length=1, max_length=100)
    properties: list[str] | None = Field(None, max_length=300)
    normalize: bool = False


class PublishIn(Strict):
    catalog_id: str | None = Field(None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:\-]+$")
    product_type: str | None = Field(None, max_length=64)


BlendComponentIn.model_rebuild()
