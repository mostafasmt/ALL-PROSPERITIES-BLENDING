"""Generic material templates for the built-in catalog.

A *template* describes a product or stream TYPE ("kerosene", "VGO", "refinery fuel gas"), not a specific
batch. Its values are typical values inside the range stated with each value (from specification limits or
commonly published ranges). Every value is labelled quality ``estimated`` / confidence ``low`` and carries a
standard uncertainty of (range width)/4, so the typical range is about +/-2 sigma. Templates exist so users
can start from something sensible and are warned that they must replace it with measured data.

Mixture templates are defined by composition (catalog compound ids); their properties are calculated from
the compound data by the blend engine at build time (``build_catalog.py``), with that provenance recorded.
Compositions are illustrative, not measured.
"""

from __future__ import annotations

from typing import Any

MWREF = "typical number-average MW (VPO / GPC literature range)"
TEMPLATE_SOURCE = "APB generic template (typical range stated per value); replace with measured data"


def P(pid: str, value: float, unit: str, lo: float, hi: float, *, t: float | None = None, ref: str | None = None,
      t_unit: str = "degC") -> dict[str, Any]:
    """A typical value with range [lo, hi] -> standard uncertainty (hi - lo) / 4."""
    d: dict[str, Any] = {
        "property": pid, "value": value, "unit": unit, "uncertainty": round((hi - lo) / 4.0, 6),
        "quality": "estimated", "confidence": "low",
        "source": {"kind": "literature", "reference": (ref + "; " if ref else "") + f"typical {lo:g}-{hi:g} {unit}"},
    }
    if t is not None:
        d["temperature"], d["temperature_unit"] = t, t_unit
    return d


def D86(*pts: tuple[float, float], ref: str = "typical distillation shape") -> dict[str, Any]:
    return {"type": "D86", "basis": "volume", "unit": "degC", "points": [list(p) for p in pts], "quality": "estimated",
            "source": {"kind": "literature", "reference": f"{ref} (generic template)"}}


def TBP(*pts: tuple[float, float], ref: str = "typical boiling range") -> dict[str, Any]:
    return {"type": "TBP", "basis": "volume", "unit": "degC", "points": [list(p) for p in pts], "quality": "estimated",
            "source": {"kind": "literature", "reference": f"{ref} (generic template)"}}


def T(id: str, name: str, category: str, product_type: str, props: list[dict[str, Any]], *, phase: str = "liquid",
      sections: tuple[str, ...] = (), synonyms: tuple[str, ...] = (), tags: tuple[str, ...] = (), refs: tuple[str, ...] = (),
      description: str = "", distillation: list[dict[str, Any]] | None = None, role: str = "unspecified",
      composition: dict[str, float] | None = None, basis: str = "mole", compute: bool = True,
      notes: str = "") -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": id, "name": name, "category": category, "phase": phase, "stream_role": role, "product_type": product_type,
        "refinery_sections": list(sections), "synonyms": list(synonyms), "tags": ["template", *tags], "template": True,
        "references": list(refs),
        "description": description or f"Generic {name.lower()}: typical values for orientation only.",
        "notes": notes or "Generic template - typical values, not a specific material. Replace with measured data.",
        "properties": props, "distillation": distillation or [],
    }
    if composition:
        d["composition"] = [{"component": k, "amount": v} for k, v in composition.items()]
        d["composition_basis"] = basis
        d["metadata"] = {"compute_from_composition": compute}
    return d


EN590, EN228, D1655, ISO8217 = "EN 590 limits", "EN 228 limits", "ASTM D1655 / DEF STAN 91-091 limits", "ISO 8217 limits"

# ---------------------------------------------------------------------------------------------- fuels
FUELS = [
    T("kerosene_generic", "Kerosene (generic)", "product", "kerosene", [
        P("density", 800, "kg/m3", 775, 840, t=15), P("flash_point", 48, "degC", 38, 60),
        P("freeze_point", -45, "degC", -55, -35), P("kinematic_viscosity", 1.4, "mm2/s", 1.0, 1.9, t=40),
        P("sulfur", 0.05, "wt%", 0.001, 0.2), P("aromatics", 18, "vol%", 10, 25), P("smoke_point", 24, "mm", 19, 30),
        P("hhv", 46.2, "MJ/kg", 45.8, 46.6), P("lhv", 43.2, "MJ/kg", 42.8, 43.6), P("carbon", 86.0, "wt%", 85.5, 86.5),
        P("hydrogen", 13.8, "wt%", 13.3, 14.3), P("molecular_weight", 165, "g/mol", 150, 180)],
      sections=("crude_unit", "hydrotreating", "blending"), synonyms=("paraffin oil", "DPK", "heating kerosene"),
      tags=("middle distillate", "fuel"), refs=("ASTM D3699", "ASTM D1655 (density range)"), role="product",
      distillation=[D86((0, 150), (10, 170), (50, 205), (90, 245), (100, 270))]),
    T("jet_a1_generic", "Jet fuel, Jet A-1 (generic)", "product", "jet_fuel", [
        P("density", 800, "kg/m3", 775, 840, t=15, ref=D1655), P("flash_point", 45, "degC", 38, 60, ref=D1655),
        P("freeze_point", -52, "degC", -60, -47, ref=D1655),
        P("kinematic_viscosity", 3.8, "mm2/s", 2.5, 8.0, t=-20, ref=D1655), P("sulfur", 0.05, "wt%", 0.0005, 0.3, ref=D1655),
        P("aromatics", 17, "vol%", 8, 25, ref=D1655), P("smoke_point", 25, "mm", 19, 35, ref=D1655),
        P("lhv", 43.2, "MJ/kg", 42.8, 43.6, ref=D1655), P("hhv", 46.2, "MJ/kg", 45.8, 46.6),
        P("mercaptan_sulfur", 10, "mg/kg", 0, 30, ref=D1655), P("tan", 0.005, "mgKOH/g", 0.0, 0.015, ref=D1655),
        P("carbon", 86.0, "wt%", 85.5, 86.5), P("hydrogen", 13.8, "wt%", 13.4, 14.3)],
      sections=("hydrotreating", "blending", "storage"), synonyms=("Jet A-1", "aviation turbine fuel", "aviation kerosene", "ATK", "AVTUR"),
      tags=("aviation", "middle distillate", "fuel"), refs=("ASTM D1655", "DEF STAN 91-091"), role="product",
      distillation=[D86((0, 155), (10, 172), (50, 200), (90, 240), (100, 265))]),
    T("gasoline_en228", "Gasoline, unleaded 95 E5 (generic)", "product", "gasoline", [
        P("density", 745, "kg/m3", 720, 775, t=15, ref=EN228), P("ron", 95.5, "-", 95, 97, ref=EN228),
        P("mon", 85.5, "-", 85, 87, ref=EN228), P("rvp", 55, "kPa", 45, 60, ref=EN228 + " (summer)"),
        P("sulfur", 5, "mg/kg", 0, 10, ref=EN228), P("benzene", 0.6, "vol%", 0, 1, ref=EN228),
        P("aromatics", 30, "vol%", 20, 35, ref=EN228), P("olefins", 10, "vol%", 0, 18, ref=EN228),
        P("oxygen", 1.8, "wt%", 0, 2.7, ref=EN228), P("e70", 33, "vol%", 22, 50, ref=EN228),
        P("e100", 55, "vol%", 46, 71, ref=EN228), P("e150", 88, "vol%", 75, 95, ref=EN228),
        P("existent_gum", 1, "mg/100mL", 0, 5, ref=EN228), P("oxidation_stability", 12, "h", 6, 24, ref=EN228),
        P("lhv", 42.9, "MJ/kg", 42.3, 43.5), P("hhv", 45.8, "MJ/kg", 45.2, 46.4), P("carbon", 85.0, "wt%", 84.0, 86.5),
        P("hydrogen", 13.3, "wt%", 12.8, 13.8)],
      sections=("blending", "storage"), synonyms=("petrol", "mogas", "Euro 95", "premium unleaded"),
      tags=("light distillate", "fuel", "motor gasoline"), refs=("EN 228",), role="product",
      distillation=[D86((0, 32), (10, 50), (50, 95), (90, 160), (100, 195))]),
    T("naphtha_full_range", "Naphtha, full range straight-run (generic)", "intermediate", "naphtha", [
        P("density", 720, "kg/m3", 690, 750, t=15), P("rvp", 60, "kPa", 40, 80), P("ron", 60, "-", 50, 70),
        P("paraffins", 65, "wt%", 55, 75), P("naphthenes", 25, "wt%", 15, 35), P("aromatics", 10, "wt%", 5, 15),
        P("olefins", 0.5, "wt%", 0, 1), P("sulfur", 0.03, "wt%", 0.005, 0.1), P("molecular_weight", 100, "g/mol", 85, 115),
        P("lhv", 44.3, "MJ/kg", 43.8, 44.8), P("hhv", 47.5, "MJ/kg", 47.0, 48.0), P("carbon", 85.2, "wt%", 84.5, 86.0),
        P("hydrogen", 14.8, "wt%", 14.0, 15.5)],
      sections=("crude_unit", "reforming", "petrochemicals"), synonyms=("straight-run naphtha", "SRN", "virgin naphtha"),
      tags=("light distillate", "feedstock"), role="intermediate",
      distillation=[D86((0, 35), (10, 55), (50, 105), (90, 160), (100, 180))]),
    T("naphtha_light", "Light naphtha (C5-C6, generic)", "intermediate", "naphtha", [
        P("density", 655, "kg/m3", 640, 670, t=15), P("rvp", 80, "kPa", 65, 95), P("ron", 70, "-", 65, 75),
        P("paraffins", 85, "wt%", 75, 95), P("naphthenes", 12, "wt%", 5, 20), P("aromatics", 2, "wt%", 0, 5),
        P("sulfur", 0.01, "wt%", 0.001, 0.05), P("molecular_weight", 80, "g/mol", 75, 90)],
      sections=("crude_unit", "isomerization"), synonyms=("LSR", "light straight-run naphtha"),
      tags=("light distillate", "feedstock"), role="intermediate",
      distillation=[D86((0, 30), (10, 38), (50, 55), (90, 75), (100, 85))]),
    T("naphtha_heavy", "Heavy naphtha (80-180 °C, generic)", "intermediate", "naphtha", [
        P("density", 750, "kg/m3", 730, 770, t=15), P("ron", 50, "-", 40, 60), P("paraffins", 50, "wt%", 40, 60),
        P("naphthenes", 35, "wt%", 25, 45), P("aromatics", 15, "wt%", 8, 22), P("sulfur", 0.03, "wt%", 0.005, 0.1),
        P("molecular_weight", 115, "g/mol", 105, 125)],
      sections=("crude_unit", "hydrotreating", "reforming"), synonyms=("HSR", "reformer feed"),
      tags=("light distillate", "feedstock"), role="intermediate",
      distillation=[D86((0, 90), (10, 105), (50, 130), (90, 165), (100, 185))]),
    T("reformate_generic", "Reformate (generic)", "blendstock", "reformate", [
        P("density", 815, "kg/m3", 800, 830, t=15), P("ron", 100, "-", 98, 102), P("mon", 89, "-", 87, 91),
        P("rvp", 40, "kPa", 30, 50), P("aromatics", 68, "vol%", 60, 75), P("benzene", 3, "vol%", 1, 5),
        P("olefins", 1, "vol%", 0, 2), P("sulfur", 0.5, "mg/kg", 0, 1)],
      sections=("reforming", "blending"), synonyms=("platformate",), tags=("gasoline component",), role="blend_component",
      distillation=[D86((0, 40), (10, 70), (50, 120), (90, 160), (100, 190))]),
    T("fcc_gasoline_generic", "FCC gasoline (generic, untreated)", "blendstock", "gasoline", [
        P("density", 740, "kg/m3", 720, 760, t=15), P("ron", 91.5, "-", 90, 93), P("mon", 79.5, "-", 78, 81),
        P("rvp", 60, "kPa", 50, 70), P("olefins", 28, "vol%", 20, 35), P("aromatics", 30, "vol%", 25, 35),
        P("benzene", 1, "vol%", 0.5, 1.5), P("sulfur", 300, "mg/kg", 50, 1000)],
      sections=("fcc", "blending"), synonyms=("cat cracked naphtha", "FCC naphtha"), tags=("gasoline component",),
      role="blend_component", distillation=[D86((0, 35), (10, 50), (50, 100), (90, 170), (100, 200))]),
    T("alkylate_generic", "Alkylate (generic)", "blendstock", "alkylate", [
        P("density", 700, "kg/m3", 690, 710, t=15), P("ron", 94, "-", 92, 96), P("mon", 92, "-", 90, 94),
        P("rvp", 40, "kPa", 30, 50), P("aromatics", 0, "vol%", 0, 0.5), P("olefins", 0.2, "vol%", 0, 1),
        P("benzene", 0, "vol%", 0, 0.1), P("sulfur", 5, "mg/kg", 0, 10)],
      sections=("alkylation", "blending"), tags=("gasoline component",), role="blend_component",
      distillation=[D86((0, 40), (10, 70), (50, 105), (90, 125), (100, 190))]),
    T("isomerate_generic", "Isomerate (generic)", "blendstock", "isomerate", [
        P("density", 655, "kg/m3", 640, 670, t=15), P("ron", 87, "-", 82, 92), P("mon", 84, "-", 80, 88),
        P("rvp", 85, "kPa", 70, 100), P("aromatics", 0, "vol%", 0, 0.5), P("benzene", 0, "vol%", 0, 0.1),
        P("sulfur", 0.5, "mg/kg", 0, 1)],
      sections=("isomerization", "blending"), tags=("gasoline component",), role="blend_component",
      distillation=[D86((0, 30), (10, 38), (50, 50), (90, 65), (100, 75))]),
    T("diesel_en590", "Diesel, ULSD EN 590 (generic)", "product", "diesel", [
        P("density", 835, "kg/m3", 820, 845, t=15, ref=EN590), P("kinematic_viscosity", 2.9, "mm2/s", 2.0, 4.5, t=40, ref=EN590),
        P("flash_point", 65, "degC", 56, 80, ref=EN590), P("cetane_number", 53, "-", 51, 56, ref=EN590),
        P("cetane_index", 51, "-", 46, 56, ref=EN590), P("sulfur", 7, "mg/kg", 0, 10, ref=EN590),
        P("polyaromatics", 4, "wt%", 1, 8, ref=EN590), P("cloud_point", -5, "degC", -15, 3),
        P("pour_point", -15, "degC", -30, -6), P("e250", 40, "vol%", 20, 64, ref=EN590), P("e350", 95, "vol%", 85, 98, ref=EN590),
        P("water_content", 0.01, "wt%", 0, 0.02, ref=EN590), P("lhv", 42.9, "MJ/kg", 42.6, 43.2),
        P("hhv", 45.7, "MJ/kg", 45.4, 46.0), P("carbon", 86.1, "wt%", 85.5, 86.7), P("hydrogen", 13.6, "wt%", 13.1, 14.1),
        P("molecular_weight", 210, "g/mol", 190, 230)],
      sections=("hydrotreating", "blending", "storage"), synonyms=("ULSD", "gasoil", "DERV", "automotive diesel"),
      tags=("middle distillate", "fuel"), refs=("EN 590",), role="product",
      distillation=[D86((0, 175), (10, 205), (50, 275), (90, 340), (95, 350), (100, 360))]),
    T("gas_oil_straight_run", "Gas oil, straight-run (generic, untreated)", "intermediate", "gas_oil", [
        P("density", 855, "kg/m3", 840, 870, t=15), P("kinematic_viscosity", 3.5, "mm2/s", 2.5, 5.0, t=40),
        P("sulfur", 0.8, "wt%", 0.1, 1.8), P("nitrogen", 0.01, "wt%", 0.003, 0.03), P("cetane_index", 50, "-", 45, 55),
        P("flash_point", 70, "degC", 60, 90), P("pour_point", -6, "degC", -15, 3), P("cloud_point", 0, "degC", -8, 6),
        P("lhv", 42.6, "MJ/kg", 42.2, 43.0), P("hhv", 45.4, "MJ/kg", 45.0, 45.8)],
      sections=("crude_unit", "hydrotreating"), synonyms=("SRGO", "AGO", "atmospheric gas oil", "heating oil"),
      tags=("middle distillate", "feedstock"), role="intermediate",
      distillation=[D86((0, 180), (10, 230), (50, 290), (90, 350), (100, 370))]),
    T("fuel_oil_vlsfo", "Fuel oil, VLSFO RMG 380 (generic)", "product", "fuel_oil", [
        P("density", 970, "kg/m3", 950, 991, t=15, ref=ISO8217), P("kinematic_viscosity", 250, "mm2/s", 180, 380, t=50, ref=ISO8217),
        P("sulfur", 0.48, "wt%", 0.40, 0.50, ref="MARPOL Annex VI 0.50 % cap"), P("flash_point", 90, "degC", 60, 120, ref=ISO8217),
        P("pour_point", 15, "degC", 0, 30, ref=ISO8217), P("micro_carbon_residue", 10, "wt%", 6, 18, ref=ISO8217),
        P("ash_content", 0.03, "wt%", 0.01, 0.1, ref=ISO8217), P("vanadium", 60, "mg/kg", 10, 350, ref=ISO8217),
        P("sodium", 20, "mg/kg", 5, 100, ref=ISO8217), P("aluminium", 15, "mg/kg", 0, 40), P("silicon", 15, "mg/kg", 0, 30),
        P("water_content", 0.2, "wt%", 0, 0.5, ref=ISO8217), P("sediment", 0.03, "wt%", 0, 0.1, ref=ISO8217),
        P("asphaltenes", 6, "wt%", 2, 12), P("lhv", 41.0, "MJ/kg", 40.5, 41.5), P("hhv", 43.6, "MJ/kg", 43.1, 44.1),
        P("carbon", 86.8, "wt%", 86.0, 87.6), P("hydrogen", 11.8, "wt%", 11.0, 12.6), P("molecular_weight", 450, "g/mol", 350, 600, ref=MWREF)],
      sections=("blending", "storage"), synonyms=("VLSFO", "bunker fuel", "marine residual fuel"), tags=("residual fuel", "fuel"),
      refs=("ISO 8217:2017", "MARPOL Annex VI"), role="product"),
    T("fuel_oil_hsfo", "Fuel oil, HSFO 380 (generic)", "product", "fuel_oil", [
        P("density", 985, "kg/m3", 970, 991, t=15, ref=ISO8217), P("kinematic_viscosity", 350, "mm2/s", 250, 380, t=50, ref=ISO8217),
        P("sulfur", 2.8, "wt%", 2.0, 3.5), P("flash_point", 90, "degC", 60, 120), P("vanadium", 150, "mg/kg", 50, 350),
        P("nickel", 40, "mg/kg", 15, 80), P("asphaltenes", 10, "wt%", 6, 15), P("micro_carbon_residue", 13, "wt%", 10, 18),
        P("lhv", 40.3, "MJ/kg", 39.8, 40.8), P("hhv", 42.7, "MJ/kg", 42.2, 43.2), P("carbon", 85.5, "wt%", 84.5, 86.5),
        P("hydrogen", 11.0, "wt%", 10.2, 11.8), P("molecular_weight", 550, "g/mol", 400, 750, ref=MWREF)],
      sections=("blending", "storage"), synonyms=("HSFO", "IFO 380", "bunker C"), tags=("residual fuel", "fuel"),
      refs=("ISO 8217:2017",), role="product"),
]

# ---------------------------------------------------------------------------------------------- heavy streams
HEAVY = [
    T("atmospheric_residue_generic", "Atmospheric residue (generic)", "intermediate", "atmospheric_residue", [
        P("density", 965, "kg/m3", 940, 990, t=15), P("kinematic_viscosity", 30, "mm2/s", 10, 100, t=100),
        P("sulfur", 2.5, "wt%", 0.5, 4.0), P("conradson_carbon", 8, "wt%", 4, 12), P("vanadium", 60, "mg/kg", 10, 200),
        P("nickel", 20, "mg/kg", 5, 60), P("asphaltenes", 5, "wt%", 1, 12), P("pour_point", 25, "degC", 10, 45),
        P("nitrogen", 0.3, "wt%", 0.1, 0.5), P("molecular_weight", 500, "g/mol", 400, 650)],
      sections=("crude_unit", "vacuum_unit", "fcc"), synonyms=("long residue", "AR", "reduced crude", "topped crude"),
      tags=("residue", "feedstock"), role="intermediate"),
    T("vgo_generic", "Vacuum gas oil (generic)", "intermediate", "vgo", [
        P("density", 920, "kg/m3", 900, 940, t=15), P("kinematic_viscosity", 8, "mm2/s", 5, 15, t=100),
        P("sulfur", 1.8, "wt%", 0.3, 3.2), P("nitrogen", 0.15, "wt%", 0.05, 0.25), P("conradson_carbon", 0.4, "wt%", 0.05, 1.0),
        P("vanadium", 0.5, "mg/kg", 0, 2), P("nickel", 0.3, "mg/kg", 0, 1.5), P("pour_point", 32, "degC", 20, 45),
        P("watson_k", 11.8, "-", 11.4, 12.2), P("molecular_weight", 400, "g/mol", 330, 470),
        P("aniline_point", 85, "degC", 70, 100)],
      sections=("vacuum_unit", "fcc", "hydrocracking", "hydrotreating"), synonyms=("VGO", "HVGO", "FCC feed"),
      tags=("feedstock", "heavy distillate"), role="intermediate",
      distillation=[TBP((0, 340), (10, 370), (30, 410), (50, 445), (70, 480), (90, 525), (100, 560))]),
    T("vacuum_residue_generic", "Vacuum residue (generic)", "intermediate", "vacuum_residue", [
        P("density", 1015, "kg/m3", 980, 1050, t=15), P("kinematic_viscosity", 2000, "mm2/s", 300, 10000, t=100,
                                                         ref="log-normal spread; the ± band is indicative"),
        P("sulfur", 3.5, "wt%", 1, 6), P("conradson_carbon", 18, "wt%", 12, 25), P("asphaltenes", 12, "wt%", 5, 25),
        P("vanadium", 150, "mg/kg", 30, 400), P("nickel", 60, "mg/kg", 20, 120), P("nitrogen", 0.5, "wt%", 0.3, 0.8),
        P("molecular_weight", 900, "g/mol", 700, 1200)],
      sections=("vacuum_unit", "coking", "visbreaking", "asphalt_plant"), synonyms=("short residue", "VR", "vacuum resid"),
      tags=("residue", "feedstock"), role="intermediate"),
    T("lco_generic", "Light cycle oil (generic)", "intermediate", "cycle_oil", [
        P("density", 950, "kg/m3", 930, 970, t=15), P("kinematic_viscosity", 3.0, "mm2/s", 2.0, 4.0, t=40),
        P("sulfur", 1.0, "wt%", 0.2, 2.5), P("cetane_index", 25, "-", 18, 32), P("aromatics", 70, "wt%", 60, 80),
        P("polyaromatics", 45, "wt%", 35, 60), P("flash_point", 70, "degC", 55, 90), P("nitrogen", 0.05, "wt%", 0.01, 0.1)],
      sections=("fcc", "hydrotreating", "blending"), synonyms=("LCO", "FCC cycle oil"), tags=("cutter stock",),
      role="intermediate", distillation=[D86((0, 200), (10, 225), (50, 270), (90, 330), (100, 355))]),
    T("slurry_oil_generic", "Slurry / decant oil (generic)", "intermediate", "slurry_oil", [
        P("density", 1075, "kg/m3", 1040, 1110, t=15), P("kinematic_viscosity", 80, "mm2/s", 20, 200, t=50),
        P("sulfur", 2.5, "wt%", 0.8, 4), P("aromatics", 80, "wt%", 70, 90), P("aluminium", 30, "mg/kg", 5, 100),
        P("silicon", 30, "mg/kg", 5, 100), P("conradson_carbon", 8, "wt%", 4, 12), P("flash_point", 110, "degC", 90, 150), P("molecular_weight", 350, "g/mol", 280, 450, ref=MWREF)],
      sections=("fcc", "blending"), synonyms=("DCO", "clarified oil", "FCC bottoms"), tags=("residue",), role="intermediate"),
    T("asphalt_50_70", "Asphalt / bitumen, paving grade 50/70 (generic)", "product", "asphalt", [
        P("penetration", 60, "dmm", 50, 70, ref="EN 12591 grade 50/70"),
        P("softening_point", 50, "degC", 46, 54, ref="EN 12591 grade 50/70"),
        P("density", 1025, "kg/m3", 1010, 1040, t=15), P("flash_point", 290, "degC", 230, 330, ref="EN 12591: >= 230 °C"),
        P("kinematic_viscosity", 400, "mm2/s", 295, 600, t=135, ref="EN 12591: >= 295 mm²/s at 135 °C"),
        P("sulfur", 4, "wt%", 1, 6.5), P("asphaltenes", 16, "wt%", 8, 25), P("vanadium", 150, "mg/kg", 20, 400), P("molecular_weight", 800, "g/mol", 600, 1100, ref=MWREF)],
      sections=("asphalt_plant", "vacuum_unit", "storage"), synonyms=("bitumen", "asphalt cement", "AC", "paving bitumen"),
      tags=("residue", "construction"), refs=("EN 12591",), role="product",
      description="Paving-grade bitumen. Semi-solid at ambient temperature; handled and blended hot (liquid phase)."),
    T("asphalt_160_220", "Asphalt / bitumen, soft grade 160/220 (generic)", "product", "asphalt", [
        P("penetration", 190, "dmm", 160, 220, ref="EN 12591 grade 160/220"),
        P("softening_point", 39, "degC", 35, 43, ref="EN 12591 grade 160/220"),
        P("density", 1015, "kg/m3", 1000, 1030, t=15), P("flash_point", 250, "degC", 220, 300),
        P("kinematic_viscosity", 250, "mm2/s", 135, 350, t=135, ref="EN 12591: >= 135 mm²/s at 135 °C"),
        P("sulfur", 3.5, "wt%", 1, 6), P("molecular_weight", 700, "g/mol", 500, 1000, ref=MWREF)],
      sections=("asphalt_plant", "storage"), synonyms=("soft bitumen",), tags=("residue", "construction"),
      refs=("EN 12591",), role="product"),
    T("petcoke_green", "Petroleum coke, green fuel grade (generic)", "product", "petroleum_coke", [
        P("sulfur", 5, "wt%", 3, 7), P("volatile_matter", 11, "wt%", 8, 14), P("fixed_carbon", 87, "wt%", 84, 90),
        P("ash_content", 0.4, "wt%", 0.1, 0.8), P("hardgrove_grindability", 55, "-", 35, 80),
        P("hhv", 34.5, "MJ/kg", 33.5, 35.5), P("vanadium", 1000, "mg/kg", 300, 2500), P("nickel", 350, "mg/kg", 150, 700),
        P("bulk_density", 800, "kg/m3", 720, 880), P("carbon", 87, "wt%", 84, 90), P("hydrogen", 3.8, "wt%", 3.0, 4.5),
        P("nitrogen", 1.5, "wt%", 1.0, 2.2)],
      phase="solid", sections=("coking", "fuel_system", "storage"), synonyms=("petcoke", "green coke", "fuel-grade coke"),
      tags=("solid fuel", "residue"), role="product",
      description="Delayed-coker green coke. Values on a dry basis; enter the as-received moisture separately."),
    T("petcoke_calcined", "Petroleum coke, calcined anode grade (generic)", "product", "petroleum_coke", [
        P("sulfur", 2, "wt%", 1, 3.5), P("volatile_matter", 0.3, "wt%", 0.1, 0.5), P("ash_content", 0.25, "wt%", 0.1, 0.4),
        P("density", 2080, "kg/m3", 2050, 2110, t=15, ref="real density (xylene), ASTM D2638"),
        P("bulk_density", 850, "kg/m3", 780, 900), P("vanadium", 200, "mg/kg", 50, 350), P("nickel", 150, "mg/kg", 50, 250), P("hhv", 33.5, "MJ/kg", 32.5, 34.5)],
      phase="solid", sections=("coking",), synonyms=("CPC", "anode coke"), tags=("carbon",), role="product"),
]

# ---------------------------------------------------------------------------------------------- crudes
CRUDES = [
    T("crude_light_sweet", "Crude oil, light sweet (generic)", "crude_oil", "crude_oil", [
        P("api_gravity", 40, "-", 37, 43), P("sulfur", 0.3, "wt%", 0.1, 0.5), P("kinematic_viscosity", 3, "mm2/s", 2, 6, t=40),
        P("pour_point", -15, "degC", -30, 0), P("tan", 0.1, "mgKOH/g", 0, 0.5), P("rvp", 40, "kPa", 25, 60),
        P("bsw", 0.3, "vol%", 0, 1), P("salt_content", 20, "mg/L", 1, 50), P("conradson_carbon", 1.5, "wt%", 0.5, 3),
        P("vanadium", 3, "mg/kg", 0, 10), P("nickel", 2, "mg/kg", 0, 8), P("asphaltenes", 0.5, "wt%", 0, 2), P("molecular_weight", 220, "g/mol", 180, 270, ref=MWREF)],
      sections=("crude_unit", "desalting", "storage"), synonyms=("light sweet crude",), tags=("crude",), role="feed",
      notes="Generic template without a distillation assay: add a TBP curve (import an assay) before cut analysis."),
    T("crude_medium_sour", "Crude oil, medium sour (generic)", "crude_oil", "crude_oil", [
        P("api_gravity", 31, "-", 28, 34), P("sulfur", 2, "wt%", 1, 3), P("kinematic_viscosity", 15, "mm2/s", 8, 30, t=40),
        P("pour_point", -10, "degC", -25, 5), P("tan", 0.2, "mgKOH/g", 0, 0.8), P("rvp", 30, "kPa", 15, 50),
        P("conradson_carbon", 5, "wt%", 3, 8), P("vanadium", 30, "mg/kg", 10, 70), P("nickel", 12, "mg/kg", 5, 30),
        P("asphaltenes", 3, "wt%", 1, 6), P("salt_content", 30, "mg/L", 5, 80), P("bsw", 0.5, "vol%", 0, 1), P("molecular_weight", 280, "g/mol", 230, 340, ref=MWREF)],
      sections=("crude_unit", "desalting", "storage"), synonyms=("medium sour crude",), tags=("crude",), role="feed",
      notes="Generic template without a distillation assay: add a TBP curve (import an assay) before cut analysis."),
    T("crude_heavy_sour", "Crude oil, heavy sour (generic)", "crude_oil", "crude_oil", [
        P("api_gravity", 19, "-", 16, 22), P("sulfur", 3.2, "wt%", 2, 4.5),
        P("kinematic_viscosity", 250, "mm2/s", 80, 800, t=40, ref="log-normal spread; the ± band is indicative"),
        P("pour_point", 0, "degC", -20, 20), P("tan", 0.4, "mgKOH/g", 0.1, 1.5), P("conradson_carbon", 11, "wt%", 8, 15),
        P("vanadium", 150, "mg/kg", 50, 400), P("nickel", 50, "mg/kg", 20, 100), P("asphaltenes", 9, "wt%", 5, 15),
        P("rvp", 20, "kPa", 5, 40), P("molecular_weight", 380, "g/mol", 320, 450, ref=MWREF)],
      sections=("crude_unit", "desalting", "storage"), synonyms=("heavy sour crude",), tags=("crude",), role="feed",
      notes="Generic template without a distillation assay: add a TBP curve (import an assay) before cut analysis."),
    T("crude_extra_heavy", "Crude oil, extra-heavy / bitumen (generic)", "crude_oil", "crude_oil", [
        P("api_gravity", 10, "-", 8, 12), P("sulfur", 4.5, "wt%", 3.5, 6),
        P("kinematic_viscosity", 800, "mm2/s", 200, 3000, t=100, ref="log-normal spread; the ± band is indicative"),
        P("conradson_carbon", 14, "wt%", 11, 18), P("asphaltenes", 16, "wt%", 12, 22), P("vanadium", 300, "mg/kg", 150, 600),
        P("nickel", 100, "mg/kg", 50, 150), P("tan", 2, "mgKOH/g", 0.5, 4), P("molecular_weight", 500, "g/mol", 420, 600, ref=MWREF)],
      sections=("crude_unit", "storage"), synonyms=("extra-heavy oil", "oil sands bitumen", "dilbit base"), tags=("crude",),
      role="feed"),
    T("condensate_generic", "Condensate (generic)", "condensate", "condensate", [
        P("api_gravity", 57, "-", 50, 65), P("sulfur", 0.08, "wt%", 0.01, 0.3), P("rvp", 70, "kPa", 40, 100),
        P("kinematic_viscosity", 0.8, "mm2/s", 0.5, 1.5, t=40), P("pour_point", -40, "degC", -60, -20),
        P("light_ends", 5, "wt%", 2, 10), P("molecular_weight", 120, "g/mol", 100, 150, ref=MWREF)],
      sections=("crude_unit", "storage"), synonyms=("natural gas condensate", "field condensate"), tags=("crude",),
      role="feed"),
]

# ---------------------------------------------------------------------------------------------- lubes, waxes, solvents
LUBES = [
    T("base_oil_group_i_sn150", "Base oil, API Group I SN150 (generic)", "product", "lube_base_oil", [
        P("kinematic_viscosity", 30, "mm2/s", 28, 33, t=40), P("kinematic_viscosity", 5.2, "mm2/s", 5.0, 5.6, t=100),
        P("viscosity_index", 97, "-", 90, 105, ref="API 1509 Group I: VI 80-120"), P("density", 865, "kg/m3", 855, 875, t=15),
        P("flash_point", 210, "degC", 195, 225), P("pour_point", -12, "degC", -18, -6),
        P("sulfur", 0.5, "wt%", 0.1, 1.0, ref="API 1509 Group I: S > 0.03 % and/or saturates < 90 %"),
        P("saturates", 75, "wt%", 65, 85), P("molecular_weight", 400, "g/mol", 350, 450, ref=MWREF)],
      sections=("lubes",), synonyms=("SN150", "solvent neutral 150"), tags=("lubricant",), refs=("API 1509 Appendix E",),
      role="product"),
    T("base_oil_group_i_sn500", "Base oil, API Group I SN500 (generic)", "product", "lube_base_oil", [
        P("kinematic_viscosity", 95, "mm2/s", 90, 105, t=40), P("kinematic_viscosity", 10.8, "mm2/s", 10.3, 11.5, t=100),
        P("viscosity_index", 95, "-", 90, 100), P("density", 885, "kg/m3", 875, 895, t=15),
        P("flash_point", 250, "degC", 235, 265), P("pour_point", -9, "degC", -15, -6), P("sulfur", 0.8, "wt%", 0.3, 1.2),
        P("saturates", 70, "wt%", 60, 80), P("molecular_weight", 520, "g/mol", 460, 580, ref=MWREF)],
      sections=("lubes",), synonyms=("SN500",), tags=("lubricant",), refs=("API 1509 Appendix E",), role="product"),
    T("base_oil_group_ii_4", "Base oil, API Group II 4 cSt (generic)", "product", "lube_base_oil", [
        P("kinematic_viscosity", 20, "mm2/s", 18, 22, t=40), P("kinematic_viscosity", 4.1, "mm2/s", 3.9, 4.4, t=100),
        P("viscosity_index", 105, "-", 100, 118, ref="API 1509 Group II: VI 80-120"), P("density", 845, "kg/m3", 835, 855, t=15),
        P("flash_point", 210, "degC", 200, 225), P("pour_point", -15, "degC", -21, -12),
        P("sulfur", 10, "mg/kg", 0, 300, ref="API 1509 Group II: S <= 0.03 %"),
        P("saturates", 99, "wt%", 90, 100, ref="API 1509 Group II: saturates >= 90 %"), P("molecular_weight", 390, "g/mol", 350, 430, ref=MWREF)],
      sections=("lubes",), synonyms=("Group II 100N",), tags=("lubricant",), refs=("API 1509 Appendix E",), role="product"),
    T("base_oil_group_iii_4", "Base oil, API Group III 4 cSt (generic)", "product", "lube_base_oil", [
        P("kinematic_viscosity", 19, "mm2/s", 17, 21, t=40), P("kinematic_viscosity", 4.2, "mm2/s", 4.0, 4.4, t=100),
        P("viscosity_index", 125, "-", 120, 135, ref="API 1509 Group III: VI >= 120"), P("density", 830, "kg/m3", 820, 840, t=15),
        P("flash_point", 220, "degC", 205, 235), P("pour_point", -18, "degC", -24, -12),
        P("sulfur", 5, "mg/kg", 0, 300, ref="API 1509 Group III: S <= 0.03 %"), P("saturates", 99.5, "wt%", 90, 100), P("molecular_weight", 400, "g/mol", 360, 440, ref=MWREF)],
      sections=("lubes", "hydrocracking"), synonyms=("VHVI", "Group III"), tags=("lubricant",), refs=("API 1509 Appendix E",),
      role="product"),
    T("base_oil_pao4", "Base oil, PAO 4 (generic)", "product", "lube_base_oil", [
        P("kinematic_viscosity", 17, "mm2/s", 16, 18, t=40), P("kinematic_viscosity", 3.9, "mm2/s", 3.8, 4.1, t=100),
        P("viscosity_index", 124, "-", 118, 130), P("density", 820, "kg/m3", 815, 825, t=15),
        P("pour_point", -66, "degC", -70, -60), P("flash_point", 215, "degC", 205, 225), P("sulfur", 0, "mg/kg", 0, 1),
        P("saturates", 100, "wt%", 99.5, 100), P("molecular_weight", 430, "g/mol", 400, 470, ref=MWREF)],
      sections=("lubes", "petrochemicals"), synonyms=("polyalphaolefin", "Group IV"), tags=("lubricant", "synthetic"),
      refs=("API 1509 Appendix E",), role="product"),
    T("paraffin_wax", "Paraffin wax, fully refined (generic)", "product", "wax", [
        P("melting_point", 59, "degC", 52, 68), P("density", 900, "kg/m3", 880, 920, t=15),
        P("kinematic_viscosity", 3.5, "mm2/s", 3.0, 6.0, t=100), P("flash_point", 220, "degC", 200, 250),
        P("sulfur", 5, "mg/kg", 0, 20), P("molecular_weight", 380, "g/mol", 320, 450, ref=MWREF)],
      phase="solid", sections=("lubes",), synonyms=("macrocrystalline wax", "slack wax (refined)"), tags=("wax",),
      role="product"),
    T("microcrystalline_wax", "Microcrystalline wax (generic)", "product", "wax", [
        P("melting_point", 75, "degC", 60, 90), P("density", 930, "kg/m3", 910, 940, t=15),
        P("kinematic_viscosity", 15, "mm2/s", 10, 25, t=100), P("flash_point", 260, "degC", 240, 290), P("molecular_weight", 600, "g/mol", 500, 800, ref=MWREF)],
      phase="solid", sections=("lubes",), synonyms=("microwax", "petrolatum wax"), tags=("wax",), role="product"),
    T("white_spirit", "White spirit / Stoddard solvent (generic)", "product", "solvent", [
        P("density", 785, "kg/m3", 770, 800, t=15), P("flash_point", 40, "degC", 38, 43), P("aromatics", 17, "wt%", 10, 25),
        P("kinematic_viscosity", 1.0, "mm2/s", 0.9, 1.2, t=40), P("sulfur", 0.01, "wt%", 0, 0.03)],
      sections=("blending",), synonyms=("mineral spirits", "Stoddard solvent", "petroleum spirit"), tags=("solvent",),
      role="product", distillation=[D86((0, 150), (10, 155), (50, 170), (90, 190), (100, 200))]),
]

# ---------------------------------------------------------------------------------------------- gases & LPG (by composition)
GAS_REF = "illustrative composition (mol%), not a specific stream"
GASES = [
    T("lpg_commercial", "LPG, commercial propane/butane mix (generic)", "product", "lpg", [],
      composition={"propane_liq": 50, "n_butane_liq": 32, "isobutane_liq": 18}, basis="mole",
      sections=("gas_plant", "blending", "storage"), synonyms=("LPG", "liquefied petroleum gas", "autogas"),
      tags=("lpg", "liquefied", "fuel"), refs=("EN 589 (autogas)", GAS_REF), role="product",
      description="Liquefied petroleum gas handled as saturated liquid; properties calculated from the composition."),
    T("propane_commercial", "Propane, commercial (HD-5 type)", "product", "lpg", [],
      composition={"propane_liq": 95, "propylene_liq": 3, "isobutane_liq": 2}, basis="mole",
      sections=("gas_plant", "storage"), synonyms=("HD-5 propane", "commercial propane"), tags=("lpg", "liquefied"),
      refs=("GPA 2140 (HD-5: >= 90 % propane, <= 5 % propylene)", GAS_REF), role="product"),
    T("butane_commercial", "Butane, commercial (generic)", "product", "lpg", [],
      composition={"n_butane_liq": 70, "isobutane_liq": 28, "propane_liq": 2}, basis="mole",
      sections=("gas_plant", "blending"), synonyms=("commercial butane", "field butane"), tags=("lpg", "liquefied"),
      refs=(GAS_REF,), role="product"),
    T("butylenes_mixed", "Butylenes, mixed C4 olefins (generic)", "intermediate", "olefins", [],
      composition={"butene_1_liq": 30, "cis_2_butene_liq": 20, "trans_2_butene_liq": 25, "isobutylene_liq": 25},
      basis="mole", sections=("fcc", "alkylation", "petrochemicals"), synonyms=("butylene", "butenes", "C4 olefins"),
      tags=("olefins", "liquefied"), refs=(GAS_REF,), role="intermediate"),
    T("xylenes_mixed", "Xylenes, mixed (generic)", "product", "aromatics", [],
      composition={"m_xylene": 44, "o_xylene": 20, "p_xylene": 19, "ethylbenzene": 17}, basis="mass",
      sections=("reforming", "petrochemicals"), synonyms=("xylene", "mixed xylenes", "C8 aromatics"),
      tags=("aromatics", "solvent"), refs=("illustrative composition (wt%)",), role="product"),
    T("natural_gas_sweet", "Natural gas, sweet pipeline quality (generic)", "gas", "natural_gas", [],
      phase="gas", composition={"methane": 93, "ethane": 3.5, "propane": 0.8, "n_butane": 0.2, "isobutane": 0.1,
                                "nitrogen": 1.4, "carbon_dioxide": 1.0},
      sections=("fuel_system", "hydrogen_plant"), synonyms=("NG", "pipeline gas", "sales gas"), tags=("gas", "fuel"),
      refs=(GAS_REF,), role="feed"),
    T("sour_gas_generic", "Sour gas (generic)", "gas", "sour_gas", [], phase="gas",
      composition={"methane": 75, "ethane": 7, "propane": 3, "n_butane": 1, "isobutane": 0.5, "hydrogen_sulfide": 8,
                   "carbon_dioxide": 4, "nitrogen": 1.5},
      sections=("amine_treating", "gas_plant"), synonyms=("raw sour gas", "acid natural gas"), tags=("gas", "toxic"),
      refs=(GAS_REF,), role="feed"),
    T("sweet_gas_generic", "Sweet gas, amine-treated (generic)", "gas", "sweet_gas", [], phase="gas",
      composition={"methane": 81.95, "ethane": 7.65, "propane": 3.28, "n_butane": 1.09, "isobutane": 0.55,
                   "nitrogen": 1.64, "carbon_dioxide": 3.8396, "hydrogen_sulfide": 0.0004},
      sections=("amine_treating", "fuel_system"), synonyms=("treated gas",), tags=("gas", "fuel"),
      refs=(GAS_REF + "; H2S about 4 ppmv after amine treating",), role="intermediate"),
    T("refinery_fuel_gas", "Refinery fuel gas (generic)", "gas", "fuel_gas", [], phase="gas",
      composition={"hydrogen": 25, "methane": 42, "ethane": 15, "ethylene": 5, "propane": 6, "propylene": 3,
                   "n_butane": 2, "nitrogen": 1.99, "hydrogen_sulfide": 0.01},
      sections=("fuel_system", "amine_treating"), synonyms=("RFG", "fuel gas", "plant fuel gas"), tags=("gas", "fuel"),
      refs=(GAS_REF,), role="fuel"),
    T("flare_gas_generic", "Flare gas (generic)", "gas", "flare_gas", [], phase="gas",
      composition={"hydrogen": 10, "methane": 45, "ethane": 12, "ethylene": 3, "propane": 10, "propylene": 5,
                   "n_butane": 5, "isobutane": 3, "nitrogen": 5, "hydrogen_sulfide": 1, "carbon_dioxide": 1},
      sections=("flare",), synonyms=("relief gas",), tags=("gas", "emissions"), refs=(GAS_REF + "; highly variable",),
      role="flare"),
    T("acid_gas_generic", "Acid gas to SRU (generic)", "gas", "acid_gas", [], phase="gas",
      composition={"hydrogen_sulfide": 88, "carbon_dioxide": 11, "methane": 1},
      sections=("amine_treating", "sulfur_recovery"), synonyms=("amine acid gas", "Claus feed"), tags=("gas", "toxic"),
      refs=(GAS_REF + " (dry basis)",), role="intermediate"),
    T("h2_rich_offgas", "Hydrogen-rich off-gas, reformer net gas (generic)", "gas", "offgas", [], phase="gas",
      composition={"hydrogen": 85, "methane": 7, "ethane": 4, "propane": 3, "n_butane": 1},
      sections=("reforming", "hydrotreating"), synonyms=("net gas", "reformer hydrogen"), tags=("gas", "hydrogen"),
      refs=(GAS_REF,), role="intermediate"),
]

# ---------------------------------------------------------------------------------------------- water, chemicals, catalysts, additives
UTILITY = [
    T("produced_water", "Produced water (generic)", "water", "produced_water", [
        P("density", 1030, "kg/m3", 1005, 1100, t=15), P("total_dissolved_solids", 50000, "mg/L", 5000, 150000),
        P("oil_in_water", 200, "mg/L", 10, 1000), P("chloride_ion", 30000, "mg/L", 3000, 90000), P("ph", 6.5, "-", 5.5, 7.5)],
      sections=("water_treatment", "desalting"), synonyms=("formation water", "oilfield brine"), tags=("water", "effluent"),
      role="effluent"),
    T("process_water", "Process water, utility quality (generic)", "water", "process_water", [
        P("density", 998, "kg/m3", 997, 999, t=15), P("total_dissolved_solids", 300, "mg/L", 50, 1000),
        P("chloride_ion", 50, "mg/L", 5, 250), P("ph", 7.5, "-", 6.5, 8.5)],
      sections=("utilities", "desalting"), synonyms=("service water", "desalter wash water"), tags=("water", "utility"),
      role="utility"),
    T("boiler_feed_water", "Boiler feed water, demineralised (generic)", "water", "process_water", [
        P("density", 999.1, "kg/m3", 999.0, 999.2, t=15), P("total_dissolved_solids", 0.5, "mg/L", 0, 2),
        P("ph", 9.0, "-", 8.5, 9.5)],
      sections=("utilities",), synonyms=("BFW", "demin water"), tags=("water", "utility"), role="utility"),
    T("sour_water", "Sour water (generic)", "water", "sour_water", [
        P("density", 998, "kg/m3", 995, 1002, t=15), P("ph", 9.0, "-", 8, 10)],
      composition={"water": 99.0, "hydrogen_sulfide": 0.5, "ammonia": 0.5}, basis="mass", compute=False,
      sections=("sour_water", "hydrotreating", "fcc"), synonyms=("SWS feed",), tags=("water", "toxic"), role="effluent",
      description="Water with dissolved H2S and NH3 (composition informational, wt%)."),
    T("caustic_50", "Caustic soda solution 50 wt% (generic)", "chemical", "caustic", [
        P("density", 1525, "kg/m3", 1515, 1535, t=20, ref="typical supplier data, 50 % NaOH at 20 °C")],
      composition={"sodium_hydroxide": 50, "water": 50}, basis="mass", compute=False,
      sections=("water_treatment", "gas_plant"), synonyms=("NaOH 50 %", "lye"), tags=("corrosive",), role="utility"),
    T("mdea_50", "MDEA solution 50 wt% (generic)", "chemical", "amine", [
        P("density", 1045, "kg/m3", 1035, 1055, t=25, ref="typical aqueous MDEA density at 25 °C")],
      composition={"mdea": 50, "water": 50}, basis="mass", compute=False,
      sections=("amine_treating",), synonyms=("lean amine", "MDEA 50 %"), tags=("gas treating",), role="utility"),
    T("sulfuric_acid_98", "Sulfuric acid 98 wt% (generic)", "chemical", "acid", [
        P("density", 1840, "kg/m3", 1835, 1845, t=15, ref="typical 98 % H2SO4 density")],
      composition={"sulfuric_acid": 98, "water": 2}, basis="mass", compute=False,
      sections=("alkylation", "water_treatment"), synonyms=("oleum-free sulfuric acid", "alky acid"), tags=("corrosive",),
      role="utility"),
]

CATALYSTS = [
    T("cat_como_hds", "Hydrotreating catalyst CoMo/Al2O3 (generic, oxide form)", "catalyst", "catalyst", [
        P("molybdenum", 90000, "mg/kg", 70000, 110000), P("cobalt", 25000, "mg/kg", 15000, 35000),
        P("surface_area", 200, "m2/g", 160, 260), P("pore_volume", 0.5, "mL/g", 0.35, 0.65),
        P("bulk_density", 700, "kg/m3", 600, 800)],
      phase="solid", sections=("hydrotreating",), synonyms=("CoMo catalyst", "HDS catalyst"), tags=("catalyst",)),
    T("cat_nimo_ht", "Hydrotreating catalyst NiMo/Al2O3 (generic, oxide form)", "catalyst", "catalyst", [
        P("molybdenum", 100000, "mg/kg", 80000, 120000), P("nickel", 25000, "mg/kg", 15000, 35000),
        P("surface_area", 180, "m2/g", 140, 240), P("pore_volume", 0.45, "mL/g", 0.3, 0.6), P("bulk_density", 750, "kg/m3", 650, 850)],
      phase="solid", sections=("hydrotreating", "hydrocracking"), synonyms=("NiMo catalyst", "HDN catalyst"), tags=("catalyst",)),
    T("cat_fcc_ecat", "FCC equilibrium catalyst (generic)", "catalyst", "catalyst", [
        P("surface_area", 140, "m2/g", 100, 180), P("bulk_density", 900, "kg/m3", 850, 950),
        P("vanadium", 2500, "mg/kg", 500, 5000), P("nickel", 1500, "mg/kg", 300, 3000), P("iron", 4000, "mg/kg", 2000, 7000),
        P("sodium", 3000, "mg/kg", 1500, 5000)],
      phase="solid", sections=("fcc",), synonyms=("E-cat", "equilibrium catalyst"), tags=("catalyst",)),
    T("cat_reforming_ptre", "Reforming catalyst Pt-Re/Al2O3 (generic)", "catalyst", "catalyst", [
        P("platinum", 3000, "mg/kg", 2500, 3500), P("surface_area", 200, "m2/g", 180, 250),
        P("bulk_density", 650, "kg/m3", 600, 750)],
      phase="solid", sections=("reforming",), synonyms=("platforming catalyst",), tags=("catalyst", "precious metal")),
    T("cat_claus_alumina", "Claus catalyst, activated alumina (generic)", "catalyst", "catalyst", [
        P("surface_area", 350, "m2/g", 300, 400), P("pore_volume", 0.45, "mL/g", 0.35, 0.55), P("bulk_density", 750, "kg/m3", 700, 800)],
      phase="solid", sections=("sulfur_recovery",), synonyms=("Claus alumina",), tags=("catalyst",)),
]

_ADD = "Proprietary formulation: properties are not generic. Enter the supplier's data sheet values."
ADDITIVES = [
    T(i, n, "additive", "additive", [], sections=("blending",), synonyms=s, tags=("additive",), notes=_ADD,
      description=d)
    for i, n, s, d in [
        ("add_pour_point_depressant", "Pour point depressant (generic)", ("PPD", "flow improver", "CFPP improver"),
         "Polymeric cold-flow improver (e.g. EVA copolymer in aromatic solvent) for middle distillates."),
        ("add_corrosion_inhibitor", "Corrosion inhibitor (generic)", ("CI",), "Film-forming corrosion inhibitor for fuels."),
        ("add_static_dissipator", "Static dissipator additive (generic)", ("SDA", "conductivity improver"),
         "Raises the electrical conductivity of jet fuel and distillates."),
        ("add_lubricity_improver", "Lubricity improver (generic)", ("LI",), "Restores lubricity of ULSD."),
        ("add_drag_reducer", "Drag reducing agent (generic)", ("DRA",), "High-molecular-weight polymer for pipelines."),
        ("add_demulsifier", "Demulsifier (generic)", ("emulsion breaker",), "Crude oil desalting / dehydration aid."),
        ("add_antifoam", "Antifoam (silicone, generic)", ("defoamer",), "Silicone antifoam for cokers and amine units."),
    ]
]

ALL = {
    "20_petroleum_templates.json": ("apb_petroleum", "Petroleum products, crudes and refinery streams (generic)",
                                    FUELS + HEAVY + CRUDES + LUBES),
    "30_gases_and_mixtures.json": ("apb_mixtures", "Gases, LPG and defined mixtures (by composition)", GASES),
    "40_utilities_chemicals.json": ("apb_utilities", "Water streams and chemical solutions (generic)", UTILITY),
    "50_catalysts_additives.json": ("apb_catalysts", "Catalysts and additives (generic)", CATALYSTS + ADDITIVES),
}
