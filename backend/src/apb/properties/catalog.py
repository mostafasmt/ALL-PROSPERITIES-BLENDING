"""Built-in property catalog.

Every property states its default blending rule and the confidence of that
rule *for this property*. Caveats in ``blend_notes`` are attached to every
blended value so that users see, e.g., that octane numbers do not blend
linearly, next to the number itself.

Temperatures are stored in K, viscosities in mm²/s (= cSt), pressures in kPa.
Default method uncertainties are engineering-judgement allowances for the
*blending rule itself* (not measurement error); they are configurable and
labelled as such in every result.
"""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache

from apb.core.provenance import Confidence
from apb.properties.registry import (
    COMPOSITION,
    MethodUncertainty,
    PropertyDefinition,
    PropertyGroup,
    PropertyRegistry,
)

G = PropertyGroup
H, M, L, U = Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW, Confidence.UNRELIABLE

T15 = 288.15
T20 = 293.15
T40 = 313.15

_NOT_BLENDABLE_SAFETY = (
    "Safety-critical property: no mixing rule is reliable enough. The blend value must be measured.",
)
_LINEAR_EXACT = ("Exact for ideal mixing (conservation of the quantity on this basis); "
                 "uncertainty comes only from the input data.",)


def _abs(v: float) -> MethodUncertainty:
    return MethodUncertainty("abs", v)


def _rel(v: float) -> MethodUncertainty:
    return MethodUncertainty("rel", v)


def _pct(pid: str, name: str, group: G, *, rule: str = "linear_mass", dimension: str = "mass_fraction",
         unit: str = "wt%", typical: tuple[float, float] = (0.0, 100.0), conf: Confidence = H,
         notes: tuple[str, ...] = _LINEAR_EXACT, standards: tuple[str, ...] = (), symbol: str = "",
         aliases: tuple[str, ...] = (), description: str = "", hard_max: float = 100.0,
         display_unit: str | None = None) -> PropertyDefinition:
    return PropertyDefinition(
        id=pid, name=name, group=group, dimension=dimension, canonical_unit=unit, default_rule=rule,
        symbol=symbol, standards=standards, hard_min=0.0, hard_max=hard_max,
        typical_min=typical[0], typical_max=typical[1], blend_confidence=conf, blend_notes=notes,
        aliases=aliases, description=description, display_unit=display_unit,
        method_uncertainty=_abs(0.0) if rule in ("linear_mass", "linear_volume", "linear_mole",
                                                  "linear_composition") and conf == H else None,
    )


def _metal(pid: str, name: str, symbol: str, typical_max: float, standards: tuple[str, ...] = (
        "ASTM D5708", "ASTM D5185", "IP 501")) -> PropertyDefinition:
    return _pct(pid, name, G.METALS, unit="mg/kg", typical=(0.0, typical_max), symbol=symbol,
                standards=standards, hard_max=1e6, display_unit="mg/kg",
                aliases=(symbol, f"{symbol} content", f"{name} content"))


def _composition(pid: str, name: str, group: G, *, conf: Confidence = H, notes: tuple[str, ...] = (),
                 standards: tuple[str, ...] = (), aliases: tuple[str, ...] = (), symbol: str = "",
                 description: str = "") -> PropertyDefinition:
    return PropertyDefinition(
        id=pid, name=name, group=group, dimension=COMPOSITION, canonical_unit="wt%",
        default_rule="linear_composition", symbol=symbol, standards=standards,
        hard_min=0.0, hard_max=100.0, typical_min=0.0, typical_max=100.0, blend_confidence=conf,
        blend_notes=(
            "Blended on the basis of the unit it was reported in (wt% -> mass fractions, vol% -> "
            "volume fractions, mol% -> mole fractions). Components reported on different bases cannot "
            "be blended without species densities / molar masses.",
            *notes,
        ),
        method_uncertainty=_abs(0.0) if conf == H else None,
        aliases=aliases, description=description,
    )


def _catalog() -> list[PropertyDefinition]:
    P: list[PropertyDefinition] = []

    # ------------------------------------------------------------------ physical
    P += [
        PropertyDefinition(
            "density", "Density", G.PHYSICAL, "density", "kg/m3", "linear_volume", symbol="ρ",
            standards=("ASTM D4052", "ASTM D1298", "ISO 12185", "ISO 3675"),
            hard_min=0.0, min_exclusive=True, hard_max=25000.0, typical_min=0.05, typical_max=1300.0,
            temperature_dependent=True, reference_temperature=T15, blend_confidence=H,
            blend_notes=("Ideal volumetric mixing (no excess volume). Light/heavy hydrocarbon blends shrink "
                         "(API MPMS Ch. 12.3); enable the shrinkage correction for binary crude/condensate blends.",),
            method_uncertainty=_rel(0.001), aliases=("rho", "density@15C", "density 15C", "d15"),
        ),
        PropertyDefinition(
            "specific_gravity", "Specific gravity 60/60°F", G.PHYSICAL, "dimensionless", "-", "linear_volume",
            symbol="SG", standards=("ASTM D4052", "ASTM D1298"), hard_min=0.0, min_exclusive=True,
            hard_max=25.0, typical_min=0.3, typical_max=1.3, blend_confidence=H,
            blend_notes=("Ideal volumetric mixing; see density.",), method_uncertainty=_rel(0.001),
            aliases=("sg", "sp gr", "relative density"),
        ),
        PropertyDefinition(
            "api_gravity", "API gravity", G.PHYSICAL, "dimensionless", "-", "derived", symbol="°API",
            standards=("ASTM D287", "ASTM D4052"), hard_min=-131.5, min_exclusive=True, hard_max=1000.0,
            typical_min=-10.0, typical_max=100.0, derived_from=("specific_gravity",), blend_confidence=H,
            blend_notes=("API gravity is NOT additive: it is computed from the blended specific gravity "
                         "(API = 141.5/SG - 131.5).",), aliases=("api", "degapi", "°api"),
        ),
        PropertyDefinition(
            "kinematic_viscosity", "Kinematic viscosity", G.TRANSPORT, "kinematic_viscosity", "mm2/s",
            "refutas", alternative_rules=("chevron_viscosity", "arrhenius_mole"), symbol="ν",
            standards=("ASTM D445", "ASTM D7042", "ISO 3104", "ASTM D7152"),
            hard_min=0.0, min_exclusive=True, hard_max=1e9, typical_min=0.2, typical_max=1e7,
            temperature_dependent=True, reference_temperature=T40, blend_confidence=M,
            blend_notes=("Viscosity blends strongly non-linearly; an index method is used. Components must be "
                         "at the same temperature: values at other temperatures are converted with ASTM D341 "
                         "only when two measurements are available.",),
            method_uncertainty=_rel(0.05), aliases=("viscosity", "kv", "kin visc", "kv40", "kv50", "kv100"),
        ),
        PropertyDefinition(
            "dynamic_viscosity", "Dynamic viscosity", G.TRANSPORT, "dynamic_viscosity", "mPa*s",
            "arrhenius_mole", symbol="μ", standards=("ASTM D7042",), hard_min=0.0, min_exclusive=True,
            hard_max=1e12, typical_min=0.005, typical_max=1e7, temperature_dependent=True,
            reference_temperature=T40, blend_confidence=L,
            blend_notes=("Ideal Arrhenius/Grunberg-Nissan mixing (no interaction term). Prefer blending "
                         "kinematic viscosity and multiplying by blend density.",),
            method_uncertainty=_rel(0.15), aliases=("mu", "absolute viscosity"),
        ),
        PropertyDefinition(
            "normal_boiling_point", "Normal boiling point", G.VOLATILITY, "temperature", "K", "not_blendable",
            symbol="Tb", hard_min=0.0, min_exclusive=True, hard_max=6000.0, typical_min=4.0, typical_max=1200.0,
            blend_confidence=U,
            blend_notes=("A mixture boils over a range: use distillation curves (TBP/D86) or a bubble-point "
                         "calculation instead.",), aliases=("boiling point", "nbp", "bp"),
        ),
        PropertyDefinition(
            "melting_point", "Melting point", G.COLD_FLOW, "temperature", "K", "not_blendable", symbol="Tm",
            hard_min=0.0, min_exclusive=True, hard_max=5000.0, typical_min=10.0, typical_max=700.0,
            blend_confidence=U, blend_notes=("Solid-liquid equilibrium of mixtures is not additive.",),
            aliases=("mp", "freezing point (pure)"),
        ),
        PropertyDefinition(
            "refractive_index", "Refractive index nD20", G.PHYSICAL, "dimensionless", "-", "lorentz_lorenz",
            alternative_rules=("linear_volume",), symbol="nD20", standards=("ASTM D1218", "ASTM D1747"),
            hard_min=1.0, hard_max=3.0, typical_min=1.3, typical_max=1.7, reference_temperature=T20,
            blend_confidence=H, blend_notes=("Lorentz-Lorenz specific refraction is volume-additive for "
                                             "ideal solutions.",), method_uncertainty=_abs(0.0005),
            aliases=("ri", "n20", "nd20"),
        ),
        PropertyDefinition(
            "surface_tension", "Surface tension", G.PHYSICAL, "surface_tension", "mN/m", "linear_mole",
            symbol="σ", standards=("ASTM D971", "ASTM D1331"), hard_min=0.0, hard_max=3000.0,
            typical_min=1.0, typical_max=80.0, temperature_dependent=True, reference_temperature=T20,
            blend_confidence=L,
            blend_notes=("Mole-fraction average is an approximation; Macleod-Sugden with parachors is "
                         "recommended for accuracy (roadmap).",), method_uncertainty=_rel(0.10),
        ),
        PropertyDefinition(
            "interfacial_tension", "Interfacial tension (vs water)", G.PHYSICAL, "surface_tension", "mN/m",
            "not_blendable", standards=("ASTM D971",), hard_min=0.0, hard_max=1000.0, typical_min=0.0,
            typical_max=60.0, temperature_dependent=True, blend_confidence=U,
            blend_notes=("Interfacial tension is dominated by surface-active trace species; not blendable.",),
            aliases=("ift",),
        ),
        PropertyDefinition(
            "watson_k", "Watson characterization factor", G.PHYSICAL, "dimensionless", "-", "linear_volume",
            symbol="Kw", hard_min=5.0, hard_max=16.0, typical_min=9.5, typical_max=13.5, blend_confidence=L,
            blend_notes=("Kw is not strictly additive; a volume average is an approximation. It is recomputed "
                         "from the blended TBP curve (MeABP) and SG when curves are available.",),
            method_uncertainty=_abs(0.1), aliases=("kw", "uop k", "k factor", "watson k"),
        ),
    ]

    # ------------------------------------------------------------------ thermal
    P += [
        PropertyDefinition(
            "heat_capacity", "Specific heat capacity", G.THERMAL, "specific_heat", "kJ/(kg*K)", "linear_mass",
            symbol="cp", hard_min=0.0, min_exclusive=True, hard_max=60.0, typical_min=0.5, typical_max=15.0,
            temperature_dependent=True, reference_temperature=T15 + 10.0, blend_confidence=M,
            blend_notes=("Mass-weighted (ideal solution, excess heat capacity neglected).",),
            method_uncertainty=_rel(0.02), aliases=("cp", "specific heat"),
        ),
        PropertyDefinition(
            "latent_heat", "Latent heat of vaporization", G.THERMAL, "specific_energy", "kJ/kg", "linear_mass",
            symbol="ΔHvap", hard_min=0.0, hard_max=5000.0, typical_min=100.0, typical_max=2500.0,
            blend_confidence=L,
            blend_notes=("Mass-weighted; for a mixture vaporization occurs over a temperature range and the "
                         "value depends on the path.",), method_uncertainty=_rel(0.05),
            aliases=("heat of vaporization", "hvap"),
        ),
        PropertyDefinition(
            "hhv", "Higher (gross) heating value", G.THERMAL, "specific_energy", "MJ/kg", "linear_mass",
            symbol="HHV", standards=("ASTM D240", "ASTM D4809"), hard_min=0.0, hard_max=150.0,
            typical_min=0.0, typical_max=142.0, blend_confidence=H,
            blend_notes=("Mass-additive (heat of mixing negligible compared with heat of combustion).",),
            method_uncertainty=_abs(0.0), aliases=("gcv", "gross calorific value", "higher heating value"),
        ),
        PropertyDefinition(
            "lhv", "Lower (net) heating value", G.THERMAL, "specific_energy", "MJ/kg", "linear_mass",
            symbol="LHV", standards=("ASTM D240", "ASTM D4809", "ASTM D4868"), hard_min=0.0, hard_max=125.0,
            typical_min=0.0, typical_max=121.0, blend_confidence=H,
            blend_notes=("Mass-additive.",), method_uncertainty=_abs(0.0),
            aliases=("ncv", "net calorific value", "lower heating value"),
        ),
        PropertyDefinition(
            "hhv_volumetric", "Higher heating value (volumetric)", G.THERMAL, "volumetric_energy", "MJ/m3",
            "derived", derived_from=("hhv", "density"), hard_min=0.0, hard_max=1e6, blend_confidence=H,
            blend_notes=("Computed from blended mass HHV and density.",),
        ),
        PropertyDefinition(
            "thermal_conductivity", "Thermal conductivity", G.TRANSPORT, "thermal_conductivity", "W/(m*K)",
            "linear_mass", symbol="k", hard_min=0.0, min_exclusive=True, hard_max=500.0, typical_min=0.01,
            typical_max=0.7, temperature_dependent=True, reference_temperature=T15 + 10.0, blend_confidence=L,
            blend_notes=("Mass-weighted approximation; Filippov/Li mixing rules recommended (roadmap).",),
            method_uncertainty=_rel(0.05),
        ),
        PropertyDefinition(
            "compressibility_factor", "Compressibility factor", G.THERMODYNAMIC, "dimensionless", "-",
            "not_blendable", symbol="Z", hard_min=0.0, min_exclusive=True, hard_max=10.0, blend_confidence=U,
            blend_notes=("Z of a mixture must be computed with an equation of state (thermo module).",),
            aliases=("z", "z factor"),
        ),
        PropertyDefinition(
            "fugacity_coefficient", "Fugacity coefficient", G.THERMODYNAMIC, "dimensionless", "-",
            "not_blendable", symbol="φ", hard_min=0.0, min_exclusive=True, hard_max=1e6, blend_confidence=U,
            blend_notes=("Species fugacity coefficients require an equation of state (thermo module).",),
        ),
        PropertyDefinition(
            "solubility", "Solubility (in the material)", G.THERMODYNAMIC, "mass_fraction", "wt%",
            "not_blendable", hard_min=0.0, hard_max=100.0, blend_confidence=U,
            blend_notes=("Solubility is an equilibrium property of the solvent-solute pair; requires "
                         "activity-coefficient or EOS modelling.",),
        ),
    ]

    # ------------------------------------------------------------------ volatility / safety
    P += [
        PropertyDefinition(
            "rvp", "Reid vapour pressure", G.VOLATILITY, "pressure", "kPa", "chevron_rvp",
            alternative_rules=("linear_volume",), symbol="RVP",
            standards=("ASTM D323", "ASTM D5191 (DVPE)", "EN 13016-1"), hard_min=0.0, hard_max=5000.0,
            typical_min=0.0, typical_max=1000.0, blend_confidence=M,
            blend_notes=("Chevron/Stewart blending index RVP^1.25 by volume. Oxygenates (ethanol) show strong "
                         "positive deviation not captured by the index: use blending RVP values for them.",),
            method_uncertainty=_rel(0.03), aliases=("reid vapor pressure", "dvpe", "vapour pressure (reid)"),
        ),
        PropertyDefinition(
            "true_vapor_pressure", "True vapour pressure", G.VOLATILITY, "pressure", "kPa", "linear_mole",
            symbol="TVP", hard_min=0.0, hard_max=1e6, typical_min=0.0, typical_max=5000.0,
            temperature_dependent=True, reference_temperature=T15 + 22.8, blend_confidence=M,
            blend_notes=("Raoult's law (ideal liquid solution): P = Σ x_i P_i^sat.",),
            method_uncertainty=_rel(0.10), aliases=("tvp", "vapor pressure", "vapour pressure"),
        ),
        PropertyDefinition(
            "flash_point", "Flash point", G.SAFETY, "temperature", "K", "wickey_chittenden",
            alternative_rules=("hu_burns_flash",), symbol="FP",
            standards=("ASTM D93 (PMCC)", "ASTM D56 (TAG)", "ASTM D3828", "ISO 2719"),
            hard_min=0.0, min_exclusive=True, hard_max=1000.0, typical_min=150.0, typical_max=673.15,
            blend_confidence=M, safety_critical=True,
            blend_notes=("Blending index (volume basis). Flash point is governed by the most volatile "
                         "components; all components must be measured by the same method (PMCC vs TAG differ). "
                         "Safety-critical: confirm by measurement before release.",),
            method_uncertainty=_abs(3.0), aliases=("fp", "flash", "flashpoint", "pmcc"),
        ),
        PropertyDefinition(
            "fire_point", "Fire point", G.SAFETY, "temperature", "K", "not_blendable",
            standards=("ASTM D92",), hard_min=0.0, min_exclusive=True, hard_max=1000.0, blend_confidence=U,
            safety_critical=True, blend_notes=_NOT_BLENDABLE_SAFETY,
        ),
        PropertyDefinition(
            "autoignition_temperature", "Autoignition temperature", G.SAFETY, "temperature", "K",
            "not_blendable", symbol="AIT", standards=("ASTM E659",), hard_min=0.0, min_exclusive=True,
            hard_max=2000.0, typical_min=450.0, typical_max=900.0, blend_confidence=U, safety_critical=True,
            blend_notes=_NOT_BLENDABLE_SAFETY + ("AIT of mixtures is often close to the LOWEST component AIT.",),
            aliases=("ait", "auto ignition temperature"),
        ),
        PropertyDefinition(
            "lower_flammability_limit", "Lower flammability limit (in air)", G.SAFETY, "volume_fraction",
            "vol%", "le_chatelier", symbol="LFL", standards=("ASTM E681",), hard_min=0.0, min_exclusive=True,
            hard_max=100.0, typical_min=0.3, typical_max=20.0, blend_confidence=M, safety_critical=True,
            blend_notes=("Le Chatelier's mixing rule on the fuel-gas mole (= volume, ideal gas) basis; "
                         "accurate for similar hydrocarbons, less so with H2/inerts.",),
            method_uncertainty=_rel(0.05), aliases=("lfl", "lel", "lower explosive limit"),
        ),
        PropertyDefinition(
            "upper_flammability_limit", "Upper flammability limit (in air)", G.SAFETY, "volume_fraction",
            "vol%", "le_chatelier", symbol="UFL", standards=("ASTM E681",), hard_min=0.0, min_exclusive=True,
            hard_max=100.0, typical_min=1.0, typical_max=100.0, blend_confidence=L, safety_critical=True,
            blend_notes=("Le Chatelier's rule is markedly less reliable for the UFL.",),
            method_uncertainty=_rel(0.15), aliases=("ufl", "uel", "upper explosive limit"),
        ),
        _composition("light_ends", "Light ends (C4 and lighter)", G.VOLATILITY,
                     aliases=("c4-", "c4 minus", "light ends content"),
                     notes=("Light ends partially flash on blending/storage; mass balance assumes no losses.",)),
        _composition("heavy_ends", "Heavy ends (residue fraction)", G.VOLATILITY,
                     aliases=("residue content",)),
    ]

    # ------------------------------------------------------------------ distillation-derived
    def dist_t(pid: str, name: str, pct: str) -> PropertyDefinition:
        return PropertyDefinition(
            pid, name, G.DISTILLATION, "temperature", "K", "from_distillation", standards=("ASTM D86",),
            hard_min=0.0, min_exclusive=True, hard_max=1500.0, typical_min=200.0, typical_max=1000.0,
            blend_confidence=M, derived_from=("distillation",),
            blend_notes=(f"Read from the blended D86 curve at {pct}; not blendable as a scalar.",),
            aliases=(pid.replace("_", " "),),
        )

    P += [
        dist_t("d86_ibp", "ASTM D86 initial boiling point", "IBP"),
        dist_t("d86_t10", "ASTM D86 10 vol% temperature", "10 vol%"),
        dist_t("d86_t50", "ASTM D86 50 vol% temperature", "50 vol%"),
        dist_t("d86_t90", "ASTM D86 90 vol% temperature", "90 vol%"),
        dist_t("d86_t95", "ASTM D86 95 vol% temperature", "95 vol%"),
        dist_t("d86_fbp", "ASTM D86 final boiling point", "FBP"),
    ]

    def evap(pid: str, name: str, t_c: float) -> PropertyDefinition:
        return PropertyDefinition(
            pid, name, G.DISTILLATION, "volume_fraction", "vol%", "from_distillation",
            alternative_rules=("linear_volume",), standards=("ASTM D86", "EN ISO 3405"), hard_min=0.0,
            hard_max=100.0, typical_min=0.0, typical_max=100.0, blend_confidence=M,
            derived_from=("distillation",),
            blend_notes=(f"Evaporated/recovered volume at {t_c:g} °C from the blended D86 curve. As a scalar it "
                         "blends ~linearly by volume except with oxygenates (ethanol raises E70 non-linearly).",),
            aliases=(f"E{t_c:g}", f"evaporated at {t_c:g}C", f"recovered at {t_c:g}C"),
        )

    P += [
        evap("e70", "Evaporated at 70 °C", 70), evap("e100", "Evaporated at 100 °C", 100),
        evap("e150", "Evaporated at 150 °C", 150), evap("e250", "Recovered at 250 °C", 250),
        evap("e350", "Recovered at 350 °C", 350),
    ]

    # ------------------------------------------------------------------ cold flow
    P += [
        PropertyDefinition(
            "pour_point", "Pour point", G.COLD_FLOW, "temperature", "K", "hu_burns_pour",
            alternative_rules=("linear_volume",), symbol="PP", standards=("ASTM D97", "ASTM D5950"),
            hard_min=0.0, min_exclusive=True, hard_max=700.0, typical_min=160.0, typical_max=400.0,
            blend_confidence=M,
            blend_notes=("Hu-Burns blending index T^12.5 (absolute temperature, volume basis). Pour point "
                         "depressant additives do not blend by index.",),
            method_uncertainty=_abs(3.0), aliases=("pp", "pour"),
        ),
        PropertyDefinition(
            "cloud_point", "Cloud point", G.COLD_FLOW, "temperature", "K", "hu_burns_cloud",
            alternative_rules=("linear_volume",), symbol="CP", standards=("ASTM D2500", "ASTM D5773"),
            hard_min=0.0, min_exclusive=True, hard_max=700.0, typical_min=180.0, typical_max=400.0,
            blend_confidence=M, blend_notes=("Hu-Burns blending index T^20 (absolute temperature, volume).",),
            method_uncertainty=_abs(2.0), aliases=("cloud",),
        ),
        PropertyDefinition(
            "freeze_point", "Freezing point (jet fuel)", G.COLD_FLOW, "temperature", "K", "hu_burns_cloud",
            alternative_rules=("linear_volume",), standards=("ASTM D2386", "ASTM D5972", "ASTM D7153"),
            hard_min=0.0, min_exclusive=True, hard_max=700.0, typical_min=180.0, typical_max=300.0,
            blend_confidence=L,
            blend_notes=("Approximated with the cloud-point (wax appearance) index; freezing point of jet "
                         "blends is non-linear and must be confirmed by measurement.",),
            method_uncertainty=_abs(3.0), aliases=("freezing point", "freeze"),
        ),
    ]

    # ------------------------------------------------------------------ fuel quality
    octane_notes = ("Octane numbers blend NON-linearly (interaction between paraffins, olefins, aromatics and "
                    "oxygenates). Linear volume blending gives an 'ideal' estimate; supply blending octane values "
                    "or pairwise interaction coefficients (rule 'interaction_volume') for accuracy.",)
    P += [
        PropertyDefinition(
            "ron", "Research octane number", G.FUEL_QUALITY, "dimensionless", "-", "linear_volume",
            alternative_rules=("interaction_volume",), symbol="RON", standards=("ASTM D2699",),
            hard_min=-100.0, hard_max=200.0, typical_min=0.0, typical_max=130.0, blend_confidence=L,
            blend_notes=octane_notes, method_uncertainty=_abs(1.0), aliases=("research octane",),
        ),
        PropertyDefinition(
            "mon", "Motor octane number", G.FUEL_QUALITY, "dimensionless", "-", "linear_volume",
            alternative_rules=("interaction_volume",), symbol="MON", standards=("ASTM D2700",),
            hard_min=-100.0, hard_max=200.0, typical_min=0.0, typical_max=130.0, blend_confidence=L,
            blend_notes=octane_notes, method_uncertainty=_abs(1.0), aliases=("motor octane",),
        ),
        PropertyDefinition(
            "aki", "Anti-knock index (R+M)/2", G.FUEL_QUALITY, "dimensionless", "-", "derived",
            derived_from=("ron", "mon"), hard_min=-100.0, hard_max=200.0, typical_min=0.0, typical_max=130.0,
            blend_confidence=L, blend_notes=("Computed from blended RON and MON.",),
            aliases=("(r+m)/2", "anti knock index", "pon"),
        ),
        PropertyDefinition(
            "octane_sensitivity", "Octane sensitivity (RON-MON)", G.FUEL_QUALITY, "dimensionless", "-",
            "derived", derived_from=("ron", "mon"), hard_min=-50.0, hard_max=100.0, typical_min=-5.0,
            typical_max=20.0, blend_confidence=L, blend_notes=("Computed from blended RON and MON.",),
            aliases=("sensitivity",),
        ),
        PropertyDefinition(
            "cetane_number", "Cetane number", G.FUEL_QUALITY, "dimensionless", "-", "linear_volume",
            alternative_rules=("interaction_volume",), symbol="CN", standards=("ASTM D613", "ASTM D6890"),
            hard_min=-50.0, hard_max=200.0, typical_min=0.0, typical_max=110.0, blend_confidence=L,
            blend_notes=("Cetane number blends approximately linearly for straight-run stocks but non-linearly "
                         "for cracked stocks and with cetane improvers.",),
            method_uncertainty=_abs(2.0), aliases=("cn", "cetane"),
        ),
        PropertyDefinition(
            "cetane_index", "Calculated cetane index (4-variable)", G.FUEL_QUALITY, "dimensionless", "-",
            "derived", alternative_rules=("linear_volume",), symbol="CCI", standards=("ASTM D4737 Proc. A",),
            derived_from=("density", "d86_t10", "d86_t50", "d86_t90"), hard_min=-50.0, hard_max=200.0,
            typical_min=10.0, typical_max=90.0, blend_confidence=M,
            blend_notes=("Recomputed with ASTM D4737 (Procedure A) from blended density and blended D86 "
                         "T10/T50/T90 when available; a cetane index is a correlation, not a measured property.",),
            method_uncertainty=_abs(2.0), aliases=("cci", "ci", "calculated cetane index"),
        ),
        PropertyDefinition(
            "aniline_point", "Aniline point", G.FUEL_QUALITY, "temperature", "K", "linear_volume",
            standards=("ASTM D611",), hard_min=0.0, min_exclusive=True, hard_max=700.0, typical_min=220.0,
            typical_max=420.0, blend_confidence=L,
            blend_notes=("Approximately volume-linear for similar stocks; not exact.",),
            method_uncertainty=_abs(2.0), aliases=("ap",),
        ),
        PropertyDefinition(
            "smoke_point", "Smoke point", G.FUEL_QUALITY, "length", "mm", "linear_volume",
            standards=("ASTM D1322",), hard_min=0.0, hard_max=200.0, typical_min=5.0, typical_max=50.0,
            blend_confidence=L,
            blend_notes=("Smoke point blends non-linearly; linear volume is an approximation (index methods "
                         "on roadmap).",), method_uncertainty=_abs(2.0),
        ),
        PropertyDefinition(
            "tan", "Total acid number", G.FUEL_QUALITY, "acid_number", "mgKOH/g", "linear_mass", symbol="TAN",
            standards=("ASTM D664", "ASTM D974"), hard_min=0.0, hard_max=500.0, typical_min=0.0,
            typical_max=10.0, blend_confidence=H,
            blend_notes=("Acid content is mass-additive; naphthenic-acid corrosivity is NOT (depends on acid "
                         "type and boiling range).",), method_uncertainty=_abs(0.0),
            aliases=("acid number", "total acid number", "neutralization number", "an"),
        ),
        PropertyDefinition(
            "tbn", "Total base number", G.FUEL_QUALITY, "acid_number", "mgKOH/g", "linear_mass", symbol="TBN",
            standards=("ASTM D2896", "ASTM D4739"), hard_min=0.0, hard_max=500.0, typical_min=0.0,
            typical_max=100.0, blend_confidence=H, blend_notes=_LINEAR_EXACT, method_uncertainty=_abs(0.0),
            aliases=("base number", "total base number"),
        ),
        PropertyDefinition(
            "water_separation", "Water separation index (WSIM)", G.FUEL_QUALITY, "dimensionless", "-",
            "not_blendable", standards=("ASTM D3948",), hard_min=0.0, hard_max=100.0, blend_confidence=U,
            blend_notes=("Governed by trace surfactants; not blendable. Measure the blend.",),
            aliases=("wsim", "msep"),
        ),
        PropertyDefinition(
            "emulsion_tendency", "Emulsion tendency / demulsibility", G.FUEL_QUALITY, "dimensionless", "-",
            "not_blendable", standards=("ASTM D1401",), hard_min=0.0, hard_max=1e6, blend_confidence=U,
            blend_notes=("Qualitative/surfactant-controlled property; not blendable.",),
        ),
        PropertyDefinition(
            "oxidation_stability", "Oxidation stability (induction period)", G.STABILITY, "time", "h",
            "not_blendable", standards=("ASTM D525", "EN 15751"), hard_min=0.0, hard_max=1e5,
            blend_confidence=U,
            blend_notes=("Antagonistic/synergistic effects dominate (e.g. FAME, cracked stocks); measure.",),
            aliases=("induction period", "rancimat"),
        ),
        PropertyDefinition(
            "existent_gum", "Existent gum (washed)", G.STABILITY, "mass_concentration", "mg/100mL",
            "linear_volume", standards=("ASTM D381",), hard_min=0.0, hard_max=1e5, typical_min=0.0,
            typical_max=50.0, blend_confidence=M, blend_notes=("Volume-additive (content per volume).",),
            method_uncertainty=_abs(0.5), aliases=("gum", "washed gum"),
        ),
        PropertyDefinition(
            "potential_gum", "Potential gum", G.STABILITY, "mass_concentration", "mg/100mL", "linear_volume",
            standards=("ASTM D873",), hard_min=0.0, hard_max=1e5, blend_confidence=L,
            blend_notes=("Gum formation depends on interactions (olefins/diolefins + oxygen); approximation.",),
            method_uncertainty=_rel(0.2),
        ),
        PropertyDefinition(
            "diene_value", "Diene value (gum former indicator)", G.STABILITY, "dimensionless", "-",
            "linear_mass", standards=("UOP 326",), hard_min=0.0, hard_max=500.0, typical_min=0.0,
            typical_max=20.0, blend_confidence=H,
            blend_notes=("g I2/100 g; mass-additive content of conjugated diolefins (gum formers).",),
            method_uncertainty=_abs(0.0), aliases=("dv", "gum formers", "gum former content", "mav"),
        ),
        PropertyDefinition(
            "bromine_number", "Bromine number", G.HYDROCARBON_TYPES, "dimensionless", "-", "linear_mass",
            standards=("ASTM D1159",), hard_min=0.0, hard_max=500.0, typical_min=0.0, typical_max=150.0,
            blend_confidence=H, blend_notes=("g Br2/100 g; mass-additive.",), method_uncertainty=_abs(0.0),
            aliases=("br no", "bromine no"),
        ),
    ]

    # ------------------------------------------------------------------ hydrocarbon types / SARA
    P += [
        PropertyDefinition(
            "molecular_weight", "Molecular weight (number average)", G.PHYSICAL, "molar_mass", "g/mol",
            "molar_mass", symbol="MW", standards=("ASTM D2503", "ASTM D2502"), hard_min=0.0,
            min_exclusive=True, hard_max=1e6, typical_min=2.0, typical_max=3000.0, blend_confidence=H,
            blend_notes=("Number-average molecular weight: MW = 1 / Σ(w_i/MW_i) (exact).",),
            method_uncertainty=_abs(0.0), aliases=("mw", "molar mass", "molecular mass", "amw"),
        ),
        PropertyDefinition(
            "carbon_hydrogen_ratio", "Carbon/hydrogen mass ratio", G.ELEMENTAL, "dimensionless", "-",
            "derived", derived_from=("carbon", "hydrogen"), hard_min=0.0, min_exclusive=True, hard_max=1e4,
            typical_min=2.9, typical_max=12.0, blend_confidence=H,
            blend_notes=("C/H ratio is not additive; it is computed from blended C and H contents.",),
            aliases=("c/h", "c/h ratio", "ch ratio"),
        ),
        PropertyDefinition(
            "hydrogen_carbon_atomic_ratio", "H/C atomic ratio", G.ELEMENTAL, "dimensionless", "-", "derived",
            # no hard maximum: hydrocarbons are <= 4 (methane), but H2/H2S-rich gases legitimately exceed it
            derived_from=("carbon", "hydrogen"), hard_min=0.0, typical_min=0.5, typical_max=4.0,
            blend_confidence=H, blend_notes=("Computed from blended C and H contents.",),
            aliases=("h/c", "h/c atomic"),
        ),
        PropertyDefinition(
            "aromaticity", "Aromaticity (aromatic carbon fraction fa)", G.HYDROCARBON_TYPES, "dimensionless",
            "-", "carbon_weighted", alternative_rules=("linear_mass",), symbol="fa",
            standards=("ASTM D5292 (NMR)",), hard_min=0.0, hard_max=1.0, typical_min=0.0, typical_max=1.0,
            blend_confidence=H, blend_notes=("fa is a fraction of carbon atoms: weighted by carbon mass.",),
            method_uncertainty=_abs(0.0), aliases=("fa", "aromatic carbon"),
        ),
        _composition("paraffins", "Paraffins (n+iso)", G.HYDROCARBON_TYPES, standards=("ASTM D6729", "ASTM D5134"),
                     aliases=("p", "paraffinic content", "paraffin content")),
        _composition("n_paraffins", "n-Paraffins", G.HYDROCARBON_TYPES, aliases=("normal paraffins",)),
        _composition("isoparaffins", "Isoparaffins", G.HYDROCARBON_TYPES),
        _composition("olefins", "Olefins", G.HYDROCARBON_TYPES, standards=("ASTM D1319 (FIA)", "ASTM D6839"),
                     aliases=("o", "olefinic content", "alkenes")),
        _composition("diolefins", "Diolefins", G.HYDROCARBON_TYPES, aliases=("dienes", "diolefin content")),
        _composition("naphthenes", "Naphthenes", G.HYDROCARBON_TYPES, aliases=("n", "naphthenic content",
                                                                                "cycloparaffins")),
        _composition("aromatics", "Aromatics", G.HYDROCARBON_TYPES,
                     standards=("ASTM D1319 (FIA)", "ASTM D5186", "EN 12916"), aliases=("a", "aromatic content")),
        _composition("polyaromatics", "Polycyclic aromatics", G.HYDROCARBON_TYPES, standards=("EN 12916",),
                     aliases=("pah", "polyaromatic hydrocarbons", "pna")),
        _composition("benzene", "Benzene", G.HYDROCARBON_TYPES, standards=("ASTM D3606", "EN 238"),
                     aliases=("benzene content",)),
        _composition("oxygenates", "Oxygenates", G.HYDROCARBON_TYPES, standards=("ASTM D4815", "EN 13132")),
        _pct("saturates", "Saturates (SARA)", G.HYDROCARBON_TYPES, standards=("ASTM D2007", "IP 469"),
             aliases=("sat",)),
        _pct("sara_aromatics", "Aromatics (SARA)", G.HYDROCARBON_TYPES, standards=("ASTM D2007", "IP 469")),
        _pct("resins", "Resins (SARA)", G.RESIDUE, standards=("ASTM D2007", "IP 469"),
             aliases=("resin content",)),
        _pct("asphaltenes", "Asphaltenes (C7 insolubles)", G.RESIDUE, standards=("ASTM D6560", "IP 143"),
             aliases=("asphaltene content", "c7 asphaltenes"), typical=(0.0, 30.0),
             notes=_LINEAR_EXACT + ("Content is additive, but blend STABILITY is not: paraffinic + asphaltenic "
                                    "blends can precipitate asphaltenes. Provide S_BN/I_N for the Wiehe "
                                    "compatibility check.",)),
        _pct("wax_content", "Wax content", G.COLD_FLOW, standards=("UOP 46", "BP 237"), typical=(0.0, 40.0),
             aliases=("wax",)),
    ]

    # ------------------------------------------------------------------ elemental
    P += [
        _pct("carbon", "Carbon", G.ELEMENTAL, standards=("ASTM D5291",), typical=(0.0, 100.0), symbol="C",
             aliases=("c content", "carbon content")),
        _pct("hydrogen", "Hydrogen", G.ELEMENTAL, standards=("ASTM D5291", "ASTM D7171"), typical=(0.0, 100.0),
             symbol="H", aliases=("h content", "hydrogen content")),
        _pct("nitrogen", "Nitrogen (total)", G.ELEMENTAL, standards=("ASTM D4629", "ASTM D5762"),
             typical=(0.0, 2.0), symbol="N", aliases=("total nitrogen", "nitrogen content")),
        _pct("basic_nitrogen", "Basic nitrogen", G.ELEMENTAL, standards=("UOP 269",), typical=(0.0, 1.0)),
        _pct("sulfur", "Sulfur (total)", G.ELEMENTAL,
             standards=("ASTM D4294", "ASTM D5453", "ASTM D2622", "ISO 8754"), typical=(0.0, 8.0), symbol="S",
             aliases=("sulphur", "total sulfur", "sulfur content", "s content")),
        _pct("oxygen", "Oxygen", G.ELEMENTAL, standards=("ASTM D5622",), typical=(0.0, 60.0), symbol="O",
             aliases=("oxygen content",)),
        _pct("chlorine", "Organic chloride", G.CONTAMINANTS, unit="mg/kg", typical=(0.0, 1000.0), symbol="Cl",
             standards=("ASTM D4929",), hard_max=1e6, display_unit="mg/kg",
             aliases=("chloride", "organic chlorides", "cl content")),
        _pct("mercaptan_sulfur", "Mercaptan sulfur", G.CONTAMINANTS, unit="mg/kg", typical=(0.0, 5000.0),
             standards=("ASTM D3227", "UOP 163"), hard_max=1e6, display_unit="mg/kg",
             aliases=("rsh", "thiol sulfur")),
        _pct("hydrogen_sulfide", "Hydrogen sulfide (dissolved)", G.CONTAMINANTS, unit="mg/kg",
             typical=(0.0, 1000.0), standards=("ASTM D5623", "IP 570", "UOP 163"), hard_max=1e6,
             display_unit="mg/kg", conf=M,
             notes=("Mass-additive only if no H2S is flashed or reacts on blending; H2S partitions to vapour.",),
             aliases=("h2s",)),
    ]

    # ------------------------------------------------------------------ metals
    P += [
        _metal("vanadium", "Vanadium", "V", 1500.0),
        _metal("nickel", "Nickel", "Ni", 500.0),
        _metal("iron", "Iron", "Fe", 500.0),
        _metal("sodium", "Sodium", "Na", 1000.0),
        _metal("calcium", "Calcium", "Ca", 500.0),
        _metal("mercury", "Mercury", "Hg", 50.0, ("UOP 938", "ASTM D7622")),
        _metal("arsenic", "Arsenic", "As", 50.0, ("ICP-MS",)),
        _metal("lead", "Lead", "Pb", 50.0, ("ASTM D3237", "ASTM D5185")),
        _metal("silicon", "Silicon", "Si", 200.0, ("ASTM D5184", "IP 501")),
        _metal("aluminium", "Aluminium", "Al", 200.0, ("ASTM D5184", "IP 501")),
        _metal("potassium", "Potassium", "K", 500.0),
        _metal("zinc", "Zinc", "Zn", 500.0),
        _metal("copper", "Copper", "Cu", 50.0),
        _metal("phosphorus", "Phosphorus", "P", 500.0),
    ]

    # ------------------------------------------------------------------ contaminants / residue
    P += [
        _composition("water_content", "Water content", G.CONTAMINANTS,
                     standards=("ASTM D6304 (KF, mass)", "ASTM D4006 (distillation, volume)", "ASTM D4928"),
                     aliases=("water", "moisture", "h2o")),
        PropertyDefinition(
            "salt_content", "Salt content (as NaCl)", G.CONTAMINANTS, "mass_concentration", "mg/L",
            "linear_volume", standards=("ASTM D3230", "ASTM D6470"), hard_min=0.0, hard_max=3e5,
            typical_min=0.0, typical_max=3000.0, blend_confidence=H,
            blend_notes=("Content per volume: volume-additive.",), method_uncertainty=_abs(0.0),
            aliases=("salt", "salts", "salt in crude"), display_unit="PTB",
        ),
        _pct("bsw", "Basic sediment and water", G.CONTAMINANTS, rule="linear_volume",
             dimension="volume_fraction", unit="vol%", standards=("ASTM D4007", "ASTM D96"),
             typical=(0.0, 5.0), aliases=("bs&w", "bs and w")),
        _pct("sediment", "Total sediment", G.CONTAMINANTS, standards=("ASTM D4870 (TSP)", "ISO 10307"),
             typical=(0.0, 1.0), aliases=("total sediment", "tsp", "sediment content"), conf=M,
             notes=("Filterable sediment content is mass-additive, but incompatible blends can generate "
                    "additional sediment (see asphaltene compatibility).",)),
        _pct("ash_content", "Ash", G.CONTAMINANTS, standards=("ASTM D482",), typical=(0.0, 0.5),
             aliases=("ash",)),
        _pct("conradson_carbon", "Conradson carbon residue", G.RESIDUE, standards=("ASTM D189",),
             typical=(0.0, 40.0), aliases=("ccr", "conradson carbon residue")),
        _pct("micro_carbon_residue", "Micro carbon residue", G.RESIDUE, standards=("ASTM D4530",),
             typical=(0.0, 40.0), aliases=("mcr", "mcrt")),
        _pct("ramsbottom_carbon", "Ramsbottom carbon residue", G.RESIDUE, standards=("ASTM D524",),
             typical=(0.0, 40.0), aliases=("rcr", "ramsbottom carbon residue")),
    ]

    # ------------------------------------------------------------------ compatibility (Wiehe)
    P += [
        PropertyDefinition(
            "solubility_blending_number", "Solubility blending number", G.COMPATIBILITY, "dimensionless", "-",
            "linear_volume", symbol="S_BN", hard_min=0.0, hard_max=500.0, typical_min=0.0, typical_max=200.0,
            blend_confidence=H,
            blend_notes=("Volume-average per the Oil Compatibility Model (Wiehe & Kennedy, Energy Fuels 2000).",),
            method_uncertainty=_abs(0.0), aliases=("sbn", "s_bn"),
        ),
        PropertyDefinition(
            "insolubility_number", "Insolubility number", G.COMPATIBILITY, "dimensionless", "-",
            "not_blendable", symbol="I_N", hard_min=0.0, hard_max=500.0, typical_min=0.0, typical_max=200.0,
            blend_confidence=U,
            blend_notes=("Not averaged. The blend is predicted compatible when S_BN(mix) > max(I_N) over "
                         "components containing asphaltenes.",), aliases=("in", "i_n"),
        ),
    ]
    P += _extensions()
    return [replace(d, phase_scope=_PHASE_SCOPE.get(d.id, d.phase_scope)) for d in P]


def _extensions() -> list[PropertyDefinition]:
    """Pure-component, gas, asphalt, coke, water-stream and catalyst properties."""
    kay = ("Pseudo-critical value of a mixture by Kay's rule (mole-fraction average). It is NOT the true "
           "critical point of the mixture; use it only as input to corresponding-states correlations.",)
    return [
        # ---- critical constants (pure components; pseudo-critical for mixtures)
        PropertyDefinition(
            "critical_temperature", "Critical temperature", G.THERMODYNAMIC, "temperature", "K", "linear_mole",
            symbol="Tc", hard_min=0.0, min_exclusive=True, hard_max=3000.0, typical_min=5.0, typical_max=1500.0,
            blend_confidence=L, blend_notes=kay, method_uncertainty=_rel(0.02), aliases=("tc",)),
        PropertyDefinition(
            "critical_pressure", "Critical pressure", G.THERMODYNAMIC, "pressure", "kPa", "linear_mole",
            symbol="Pc", hard_min=0.0, min_exclusive=True, hard_max=1e6, typical_min=100.0, typical_max=25000.0,
            blend_confidence=L, blend_notes=kay, method_uncertainty=_rel(0.05), aliases=("pc",)),
        PropertyDefinition(
            "acentric_factor", "Acentric factor", G.THERMODYNAMIC, "dimensionless", "-", "linear_mole",
            symbol="ω", hard_min=-1.0, hard_max=3.0, typical_min=-0.3, typical_max=2.0, blend_confidence=L,
            blend_notes=("Mole-fraction average (common mixing rule for corresponding-states methods).",),
            method_uncertainty=_abs(0.01), aliases=("omega", "acentric")),
        # ---- gases
        PropertyDefinition(
            "gas_relative_density", "Relative density of gas (air = 1)", G.PHYSICAL, "dimensionless", "-",
            "linear_mole", symbol="SG_gas", standards=("ISO 6976", "GPA 2172"), hard_min=0.0, min_exclusive=True,
            hard_max=10.0, typical_min=0.05, typical_max=3.0, blend_confidence=H,
            blend_notes=("Mole-fraction average: exact for ideal gases (SG = M/M_air).",),
            method_uncertainty=_rel(0.002), aliases=("gas gravity", "gas specific gravity")),
        PropertyDefinition(
            "wobbe_index", "Wobbe index (gross)", G.THERMAL, "volumetric_energy", "MJ/m3", "derived",
            standards=("ISO 6976", "EN 16726"), hard_min=0.0, hard_max=200.0, typical_min=10.0, typical_max=90.0,
            blend_confidence=M, derived_from=("hhv_volumetric", "gas_relative_density"),
            blend_notes=("W = HHV(volumetric, 15 °C) / sqrt(relative density); ideal-gas basis.",),
            aliases=("wobbe",)),
        _composition("h2s_content", "Hydrogen sulfide content", G.CONTAMINANTS, symbol="H2S",
                     standards=("ASTM D5504", "GPA 2261", "ISO 6326"),
                     description="H2S in a gas or LPG stream, on the reported composition basis.",
                     aliases=("h2s", "h2s in gas")),
        # ---- bitumen / asphalt
        PropertyDefinition(
            "penetration", "Penetration at 25 °C", G.PHYSICAL, "length", "dmm", "log_mass", symbol="Pen",
            standards=("ASTM D5", "EN 1426"), hard_min=0.0, min_exclusive=True, hard_max=1000.0,
            typical_min=1.0, typical_max=500.0, blend_confidence=M, display_unit="dmm",
            blend_notes=("log(pen) is mass-weighted (Shell Bitumen Handbook); valid for bitumens of similar "
                         "origin. Measure the blend for specification.",),
            method_uncertainty=_rel(0.10), aliases=("pen", "needle penetration")),
        PropertyDefinition(
            "softening_point", "Softening point (ring and ball)", G.PHYSICAL, "temperature", "K", "linear_mass",
            symbol="SP", standards=("ASTM D36", "EN 1427"), hard_min=0.0, min_exclusive=True, hard_max=600.0,
            typical_min=290.0, typical_max=420.0, blend_confidence=M,
            blend_notes=("Mass-weighted (Shell Bitumen Handbook practice); approximate.",),
            method_uncertainty=_abs(2.0), aliases=("r&b", "ring and ball")),
        PropertyDefinition(
            "viscosity_index", "Viscosity index", G.TRANSPORT, "dimensionless", "-", "not_blendable", symbol="VI",
            standards=("ASTM D2270", "ISO 2909"), hard_min=-500.0, hard_max=500.0, typical_min=-50.0,
            typical_max=250.0, blend_confidence=U,
            blend_notes=("Not averaged: compute VI from the blended kinematic viscosities at 40 °C and 100 °C "
                         "(ASTM D2270), or measure.",), aliases=("vi",)),
        # ---- petroleum coke / solids
        _pct("volatile_matter", "Volatile combustible matter", G.RESIDUE, standards=("ASTM D4421", "ASTM D3175"),
             typical=(0.0, 60.0), aliases=("vcm", "volatile matter")),
        _pct("fixed_carbon", "Fixed carbon", G.RESIDUE, standards=("ASTM D3172",), typical=(0.0, 100.0)),
        PropertyDefinition(
            "hardgrove_grindability", "Hardgrove grindability index", G.PHYSICAL, "dimensionless", "-",
            "not_blendable", symbol="HGI", standards=("ASTM D409",), hard_min=0.0, hard_max=200.0,
            typical_min=20.0, typical_max=120.0, blend_confidence=U,
            blend_notes=("Not additive; measure the blend.",), aliases=("hgi",)),
        PropertyDefinition(
            "bulk_density", "Bulk density", G.PHYSICAL, "density", "kg/m3", "not_blendable", symbol="ρb",
            standards=("ASTM D4292", "ASTM D4164"), hard_min=0.0, min_exclusive=True, hard_max=25000.0,
            typical_min=100.0, typical_max=3000.0, blend_confidence=U,
            blend_notes=("Depends on particle packing; not additive. Measure the blend.",)),
        # ---- catalysts
        PropertyDefinition(
            "surface_area", "Specific surface area (BET)", G.PHYSICAL, "specific_surface_area", "m2/g",
            "linear_mass", standards=("ASTM D3663",), hard_min=0.0, hard_max=3000.0, typical_min=0.0,
            typical_max=1500.0, blend_confidence=H, blend_notes=_LINEAR_EXACT, method_uncertainty=_abs(0.0),
            aliases=("bet", "bet surface area")),
        PropertyDefinition(
            "pore_volume", "Pore volume", G.PHYSICAL, "specific_volume", "mL/g", "linear_mass",
            standards=("ASTM D4222", "ASTM D4284"), hard_min=0.0, hard_max=10.0, typical_min=0.0, typical_max=2.0,
            blend_confidence=H, blend_notes=_LINEAR_EXACT, method_uncertainty=_abs(0.0)),
        _metal("molybdenum", "Molybdenum", "Mo", 2e5),
        _metal("cobalt", "Cobalt", "Co", 1e5),
        _metal("platinum", "Platinum", "Pt", 1e4),
        # ---- water streams
        PropertyDefinition(
            "ph", "pH", G.CONTAMINANTS, "dimensionless", "-", "not_blendable", symbol="pH",
            standards=("ASTM D1293",), hard_min=-2.0, hard_max=16.0, typical_min=0.0, typical_max=14.0,
            blend_confidence=U, blend_notes=("pH is not additive (buffering, equilibria); measure the blend.",)),
        _pct("total_dissolved_solids", "Total dissolved solids", G.CONTAMINANTS, rule="linear_volume",
             dimension="mass_concentration", unit="mg/L", typical=(0.0, 300000.0), hard_max=1e6,
             standards=("ASTM D5907", "SM 2540 C"), aliases=("tds",)),
        _pct("oil_in_water", "Oil in water", G.CONTAMINANTS, rule="linear_volume", dimension="mass_concentration",
             unit="mg/L", typical=(0.0, 10000.0), hard_max=1e6, standards=("ASTM D8193", "ISO 9377-2"),
             aliases=("oiw", "oil content in water")),
        _pct("chloride_ion", "Chloride (dissolved)", G.CONTAMINANTS, rule="linear_volume",
             dimension="mass_concentration", unit="mg/L", typical=(0.0, 200000.0), hard_max=1e6,
             standards=("ASTM D512",), aliases=("chloride", "cl-")),
    ]


# Physical meaning of each default rule with respect to the phases of the components (see
# PropertyDefinition.phase_scope). Properties not listed are conserved per mass/mole ("any").
_PHASE_SCOPE: dict[str, str] = {
    **dict.fromkeys(("density", "thermal_conductivity", "surface_area", "pore_volume"), "same_phase"),
    **dict.fromkeys(("specific_gravity", "watson_k", "refractive_index", "surface_tension", "wax_content",
                     "asphaltenes", "resins", "saturates", "sara_aromatics", "conradson_carbon",
                     "micro_carbon_residue", "ramsbottom_carbon", "ash_content", "sediment",
                     "volatile_matter", "fixed_carbon", "softening_point", "penetration",
                     "solubility_blending_number", "tan", "tbn", "bromine_number", "diene_value", "aromaticity",
                     "latent_heat"), "condensed"),
    **dict.fromkeys(("kinematic_viscosity", "dynamic_viscosity", "flash_point", "pour_point", "cloud_point",
                     "freeze_point", "rvp", "true_vapor_pressure", "smoke_point", "ron", "mon", "cetane_number",
                     "aniline_point", "existent_gum", "potential_gum", "bsw", "salt_content",
                     "total_dissolved_solids", "oil_in_water", "chloride_ion"), "liquid"),
    # Le Chatelier applies to the composition of a flammable GAS/VAPOUR mixture, not to liquid compositions
    **dict.fromkeys(("gas_relative_density", "lower_flammability_limit", "upper_flammability_limit"), "gas"),
}


@lru_cache(maxsize=1)
def _frozen_catalog() -> tuple[PropertyDefinition, ...]:
    return tuple(_catalog())


def default_registry() -> PropertyRegistry:
    """A fresh registry populated with the built-in catalog (safe to extend)."""
    reg = PropertyRegistry()
    reg.extend(_frozen_catalog())
    return reg
