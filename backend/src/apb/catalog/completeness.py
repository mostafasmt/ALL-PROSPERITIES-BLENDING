"""Property completeness: which properties of a material are known, estimated, correlated, missing or unreliable.

Each material is checked against a *profile* - the properties an engineer needs for that kind of material
(e.g. a diesel needs density, viscosity, flash point, sulfur, cetane and distillation; a fuel gas needs
molecular weight, heating value and density). Profiles are selected by product type, then chemical family
or category/phase, and are a registry: plugins can add or replace profiles.

Status of each property (best available value):

    known       measured or reference data
    correlated  calculated or correlated from other data
    estimated   estimated, assumed or generic-template value
    unreliable  any value with confidence "unreliable"
    missing     required/recommended by the profile but absent

``ready`` is False when a *required* property is missing or unreliable: calculations may still run, but the
UI asks the user to confirm with a clear warning.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apb.core.provenance import Confidence, DataQuality
from apb.models.material import Material, MaterialCategory, Phase

STATUSES = ("known", "correlated", "estimated", "unreliable", "missing")
_QUALITY_STATUS = {DataQuality.MEASURED: "known", DataQuality.REFERENCE: "known",
                   DataQuality.CALCULATED: "correlated", DataQuality.CORRELATED: "correlated",
                   DataQuality.SIMULATED: "correlated", DataQuality.ESTIMATED: "estimated",
                   DataQuality.ASSUMED: "estimated"}
DISTILLATION = "distillation"  # pseudo-property: any distillation curve


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    required: tuple[str, ...]
    recommended: tuple[str, ...] = ()
    # alternatives: a requirement is met by any property in the group (e.g. density OR SG OR API)
    alternatives: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "required": list(self.required),
                "recommended": list(self.recommended),
                "alternatives": {k: list(v) for k, v in self.alternatives.items()}}


_DENS: dict[str, tuple[str, ...]] = {"density": ("density", "specific_gravity", "api_gravity")}
_CN: dict[str, tuple[str, ...]] = {"cetane_number": ("cetane_number", "cetane_index")}
_CCR: dict[str, tuple[str, ...]] = {
    "conradson_carbon": ("conradson_carbon", "micro_carbon_residue", "ramsbottom_carbon")}

BUILTIN_PROFILES = [
    Profile("gasoline", "Gasoline / naphtha / light blendstock",
            ("density", "rvp", "ron", "mon", "sulfur", DISTILLATION),
            ("aromatics", "olefins", "benzene", "oxygen", "existent_gum", "molecular_weight", "lhv"), _DENS),
    Profile("naphtha", "Naphtha (feedstock)", ("density", "sulfur", DISTILLATION),
            ("paraffins", "naphthenes", "aromatics", "rvp", "molecular_weight", "ron"), _DENS),
    Profile("kerosene", "Kerosene / jet fuel",
            ("density", "flash_point", "freeze_point", "sulfur", "kinematic_viscosity", DISTILLATION),
            ("aromatics", "smoke_point", "lhv", "mercaptan_sulfur", "tan"), _DENS),
    Profile("diesel", "Diesel / gas oil",
            ("density", "kinematic_viscosity", "flash_point", "sulfur", "cetane_number", DISTILLATION),
            ("cloud_point", "pour_point", "polyaromatics", "water_content", "lhv"), {**_DENS, **_CN}),
    Profile("fuel_oil", "Fuel oil / residue",
            ("density", "kinematic_viscosity", "sulfur", "flash_point", "pour_point", "conradson_carbon"),
            ("vanadium", "nickel", "sodium", "aluminium", "silicon", "ash_content", "water_content", "asphaltenes",
             "sediment", "lhv"), {**_DENS, **_CCR}),
    Profile("vgo", "Vacuum gas oil / cracker feed",
            ("density", "sulfur", "nitrogen", "conradson_carbon", "kinematic_viscosity", DISTILLATION),
            ("vanadium", "nickel", "watson_k", "molecular_weight", "basic_nitrogen", "aniline_point"),
            {**_DENS, **_CCR}),
    Profile("crude_oil", "Crude oil / condensate",
            ("density", "sulfur", DISTILLATION, "kinematic_viscosity", "pour_point", "tan"),
            ("bsw", "salt_content", "vanadium", "nickel", "asphaltenes", "rvp", "conradson_carbon", "light_ends",
             "hydrogen_sulfide", "water_content"), {**_DENS, **_CCR}),
    Profile("asphalt", "Asphalt / bitumen", ("penetration", "softening_point", "density", "flash_point"),
            ("kinematic_viscosity", "sulfur", "asphaltenes"), _DENS),
    Profile("petroleum_coke", "Petroleum coke", ("sulfur", "volatile_matter", "ash_content", "hhv"),
            ("vanadium", "nickel", "hardgrove_grindability", "bulk_density", "fixed_carbon", "water_content")),
    Profile("lube_base_oil", "Lubricant base oil",
            ("kinematic_viscosity", "viscosity_index", "density", "flash_point", "pour_point"),
            ("sulfur", "saturates"), _DENS),
    Profile("wax", "Wax", ("melting_point", "kinematic_viscosity", "density"), ("flash_point", "sulfur")),
    Profile("lpg", "LPG / liquefied light hydrocarbons", ("density", "true_vapor_pressure", "molecular_weight"),
            ("sulfur", "h2s_content", "hhv", "lhv", "mon"), _DENS),
    Profile("gas", "Gas / gas mixture", ("molecular_weight", "hhv", "density"),
            ("lhv", "h2s_content", "gas_relative_density", "lower_flammability_limit", "heat_capacity")),
    Profile("water", "Water stream", ("density", "ph"), ("total_dissolved_solids", "oil_in_water", "chloride_ion")),
    Profile("catalyst", "Catalyst", ("surface_area", "bulk_density"), ("pore_volume",)),
    Profile("additive", "Additive / chemical product", ("density", "flash_point"),
            ("kinematic_viscosity", "molecular_weight", "sulfur", "nitrogen")),
    Profile("pure_liquid", "Pure compound (liquid or solid)",
            ("molecular_weight", "normal_boiling_point", "density", "critical_temperature", "critical_pressure"),
            ("acentric_factor", "melting_point", "kinematic_viscosity", "true_vapor_pressure", "flash_point",
             "heat_capacity", "hhv", "lhv", "refractive_index")),
    Profile("pure_gas", "Pure compound (gas)",
            ("molecular_weight", "normal_boiling_point", "critical_temperature", "critical_pressure",
             "acentric_factor"),
            ("density", "heat_capacity", "hhv", "lhv", "lower_flammability_limit", "autoignition_temperature")),
    Profile("pseudo_component", "Pseudo-component (assay)",
            ("normal_boiling_point", "specific_gravity", "molecular_weight"),
            ("critical_temperature", "critical_pressure", "acentric_factor", "watson_k")),
    Profile("generic", "Generic material", ("density",), ("molecular_weight", "sulfur", "hhv"), _DENS),
]

_BY_PRODUCT_TYPE = {
    "gasoline": "gasoline", "reformate": "gasoline", "alkylate": "gasoline", "isomerate": "gasoline",
    "naphtha": "naphtha", "kerosene": "kerosene", "jet_fuel": "kerosene", "diesel": "diesel", "gas_oil": "diesel",
    "cycle_oil": "diesel", "fuel_oil": "fuel_oil", "marine_fuel": "fuel_oil", "atmospheric_residue": "fuel_oil",
    "vacuum_residue": "fuel_oil", "slurry_oil": "fuel_oil", "vgo": "vgo", "refinery_feed": "vgo",
    "crude_oil": "crude_oil", "condensate": "crude_oil", "asphalt": "asphalt", "petroleum_coke": "petroleum_coke",
    "lube_base_oil": "lube_base_oil", "wax": "wax", "lpg": "lpg", "water": "water", "produced_water": "water",
    "process_water": "water", "sour_water": "water", "catalyst": "catalyst", "additive": "additive",
    "pseudo_component": "pseudo_component", "assay_cut": "pseudo_component",
}


@dataclass
class ProfileRegistry:
    profiles: dict[str, Profile] = field(default_factory=lambda: {p.id: p for p in BUILTIN_PROFILES})
    by_product_type: dict[str, str] = field(default_factory=lambda: dict(_BY_PRODUCT_TYPE))

    def register(self, profile: Profile, product_types: tuple[str, ...] = (), *, replace: bool = False) -> None:
        if profile.id in self.profiles and not replace:
            raise ValueError(f"completeness profile '{profile.id}' already registered")
        self.profiles[profile.id] = profile
        for pt in product_types:
            self.by_product_type[pt] = profile.id

    def select(self, material: Material, product_type: str | None = None) -> Profile:
        pid = self.by_product_type.get(product_type or "")
        if pid:
            return self.profiles[pid]
        cat = material.category
        if cat == MaterialCategory.PURE_COMPONENT:
            return self.profiles["pure_gas" if material.phase == Phase.GAS else "pure_liquid"]
        if cat == MaterialCategory.PSEUDO_COMPONENT or cat == MaterialCategory.PRODUCT_CUT:
            return self.profiles["pseudo_component"]
        if cat in (MaterialCategory.CRUDE_OIL, MaterialCategory.CONDENSATE):
            return self.profiles["crude_oil"]
        if cat == MaterialCategory.WATER:
            return self.profiles["water"]
        if cat == MaterialCategory.CATALYST:
            return self.profiles["catalyst"]
        if cat == MaterialCategory.ADDITIVE:
            return self.profiles["additive"]
        if material.phase == Phase.GAS or cat == MaterialCategory.GAS:
            return self.profiles["gas"]
        return self.profiles["generic"]


def _status_of(material: Material, pid: str) -> tuple[str, dict[str, Any] | None]:
    if pid == DISTILLATION:
        if not material.distillation:
            return "missing", None
        c = material.distillation[0]
        return _QUALITY_STATUS.get(c.quality, "estimated"), {"curve_type": c.curve_type.value,
                                                            "quality": c.quality.value}
    pv = material.properties.best(pid)
    if pv is None:
        return "missing", None
    if pv.confidence == Confidence.UNRELIABLE:
        return "unreliable", {"quality": pv.quality.value, "confidence": pv.confidence.label}
    return _QUALITY_STATUS[pv.quality], {"quality": pv.quality.value, "confidence": pv.confidence.label,
                                        "source": pv.source.kind}


def completeness(material: Material, profiles: ProfileRegistry | None = None, *,
                 product_type: str | None = None) -> dict[str, Any]:
    """Completeness report for one material (JSON-ready)."""
    reg = profiles or ProfileRegistry()
    prof = reg.select(material, product_type)
    rows: list[dict[str, Any]] = []
    listed: set[str] = set()

    def row(pid: str, level: str) -> None:
        options = prof.alternatives.get(pid, (pid,))
        best_status, best_detail, used = "missing", None, pid
        order = {s: i for i, s in enumerate(STATUSES)}
        for opt in options:
            s, detail = _status_of(material, opt)
            if order[s] < order[best_status]:
                best_status, best_detail, used = s, detail, opt
        rows.append({"property_id": used, "requirement": pid, "level": level, "status": best_status,
                     "alternatives": list(options) if len(options) > 1 else [], **(best_detail or {})})
        listed.update(options)

    for pid in prof.required:
        row(pid, "required")
    for pid in prof.recommended:
        if pid not in listed:
            row(pid, "recommended")
    for pid in material.properties.ids():  # everything else the material has
        if pid not in listed:
            s, detail = _status_of(material, pid)
            rows.append({"property_id": pid, "requirement": pid, "level": "other", "status": s, "alternatives": [],
                         **(detail or {})})
            listed.add(pid)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    req = [r for r in rows if r["level"] == "required"]
    req_ok = [r for r in req if r["status"] not in ("missing", "unreliable")]
    missing_required = [r["requirement"] for r in req if r["status"] in ("missing", "unreliable")]
    score = round(100.0 * len(req_ok) / len(req), 1) if req else 100.0
    estimated_required = [r["requirement"] for r in req if r["status"] == "estimated"]
    return {"material_id": material.id, "profile": prof.to_dict(), "rows": rows, "counts": counts,
            "required_total": len(req), "required_met": len(req_ok), "score": score,
            "missing_required": missing_required, "estimated_required": estimated_required,
            "ready": not missing_required}


def summary(report: dict[str, Any]) -> dict[str, Any]:
    """Compact form stored with catalog rows (for list views and filtering)."""
    return {"score": report["score"], "ready": report["ready"], "counts": report["counts"],
            "missing_required": report["missing_required"], "estimated_required": report["estimated_required"],
            "profile": report["profile"]["id"]}
