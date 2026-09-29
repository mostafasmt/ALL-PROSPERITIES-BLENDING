"""Generate the illustrative sample dataset (src/apb/data/samples.json).

ALL VALUES ARE ILLUSTRATIVE (typical orders of magnitude for demonstration and
testing). They are labelled quality="assumed" with a 'sample' source and must
never be used as design data.
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "apb" / "data" / "samples.json"
SRC = {"kind": "sample", "reference": "Illustrative sample data - NOT measured; typical magnitudes only"}


def p(prop, value, unit=None, t=None, u=None):
    d = {"property": prop, "value": value, "unit": unit, "quality": "assumed", "source": SRC}
    if t is not None:
        d.update(temperature=t, temperature_unit="degC")
    if u is not None:
        d["uncertainty"] = u
    return d


def d86(points):
    return {"type": "D86", "basis": "volume", "unit": "degC", "points": points, "quality": "assumed", "source": SRC}


def tbp(points):
    return {"type": "TBP", "basis": "volume", "unit": "degC", "points": points, "quality": "assumed", "source": SRC}


def mat(mid, name, category, props, curves=(), role="blend_component", phase="liquid", pcurves=(), **kw):
    return {"id": mid, "name": name, "category": category, "phase": phase, "stream_role": role,
            "properties": props, "distillation": list(curves), "property_curves": list(pcurves),
            "tags": ["sample"], **kw}


GASOLINE = [
    mat("reformate", "Reformate (sample)", "blendstock", [
        p("density", 815, "kg/m3", 15, 0.5), p("ron", 98.0, "-"), p("mon", 88.0, "-"), p("rvp", 30, "kPa"),
        p("sulfur", 1, "mg/kg"), p("benzene", 1.8, "vol%"), p("aromatics", 65, "vol%"), p("olefins", 1, "vol%"),
        p("oxygen", 0, "wt%")], [d86([[0, 45], [10, 75], [50, 125], [90, 165], [100, 195]])]),
    mat("fcc_gasoline", "FCC gasoline, post-treated (sample)", "blendstock", [
        p("density", 740, "kg/m3", 15, 0.5), p("ron", 91.5, "-"), p("mon", 80.5, "-"), p("rvp", 55, "kPa"),
        p("sulfur", 22, "mg/kg"), p("benzene", 0.9, "vol%"), p("aromatics", 28, "vol%"), p("olefins", 30, "vol%"),
        p("oxygen", 0, "wt%")], [d86([[0, 35], [10, 50], [50, 95], [90, 170], [100, 200]])]),
    mat("alkylate", "Alkylate (sample)", "blendstock", [
        p("density", 695, "kg/m3", 15, 0.5), p("ron", 95.0, "-"), p("mon", 93.0, "-"), p("rvp", 35, "kPa"),
        p("sulfur", 2, "mg/kg"), p("benzene", 0.0, "vol%"), p("aromatics", 0.2, "vol%"), p("olefins", 0.2, "vol%"),
        p("oxygen", 0, "wt%")], [d86([[0, 40], [10, 70], [50, 105], [90, 130], [100, 190]])]),
    mat("isomerate", "Isomerate (sample)", "blendstock", [
        p("density", 650, "kg/m3", 15, 0.5), p("ron", 88.0, "-"), p("mon", 86.0, "-"), p("rvp", 85, "kPa"),
        p("sulfur", 1, "mg/kg"), p("benzene", 0.0, "vol%"), p("aromatics", 0.0, "vol%"), p("olefins", 0.0, "vol%"),
        p("oxygen", 0, "wt%")], [d86([[0, 30], [10, 40], [50, 55], [90, 75], [100, 90]])]),
    mat("n_butane", "n-Butane (sample blending values)", "blendstock", [
        p("density", 584, "kg/m3", 15), p("ron", 93.0, "-"), p("mon", 90.0, "-"), p("rvp", 356, "kPa"),
        p("sulfur", 1, "mg/kg"), p("benzene", 0.0, "vol%"), p("aromatics", 0.0, "vol%"), p("olefins", 0.0, "vol%"),
        p("oxygen", 0, "wt%"), p("molecular_weight", 58.12, "g/mol")],
        [tbp([[0, -1.0], [50, -0.5], [100, 0.0]])], component_id="nC4H10",
        description="Pure component: isothermal boiling approximated by a 1 K TBP range."),
    mat("mtbe", "MTBE (sample blending values)", "blendstock", [
        p("density", 745, "kg/m3", 15), p("ron", 118.0, "-"), p("mon", 101.0, "-"), p("rvp", 55, "kPa"),
        p("sulfur", 5, "mg/kg"), p("benzene", 0.0, "vol%"), p("aromatics", 0.0, "vol%"), p("olefins", 0.0, "vol%"),
        p("oxygen", 18.15, "wt%"), p("molecular_weight", 88.15, "g/mol")],
        [tbp([[0, 54.7], [50, 55.2], [100, 55.7]])], component_id="MTBE",
        description="Blending octane/RVP values are typical literature-style blending values, not pure-component "
                    "data."),
]

DIESEL = [
    mat("sr_diesel", "Straight-run diesel (sample)", "intermediate", [
        p("density", 850, "kg/m3", 15, 0.5), p("sulfur", 1.2, "wt%"), p("nitrogen", 150, "mg/kg"),
        p("kinematic_viscosity", 3.8, "cSt", 40), p("kinematic_viscosity", 1.45, "cSt", 100),
        p("flash_point", 72, "degC"), p("cloud_point", -3, "degC"), p("pour_point", -9, "degC"),
        p("cetane_number", 50, "-"), p("polyaromatics", 7, "wt%"), p("aromatics", 28, "wt%")],
        [d86([[0, 200], [10, 230], [50, 285], [90, 345], [95, 360], [100, 370]])]),
    mat("ulsd", "Hydrotreated diesel, ULSD (sample)", "blendstock", [
        p("density", 835, "kg/m3", 15, 0.5), p("sulfur", 7, "mg/kg", u=1), p("kinematic_viscosity", 3.0, "cSt", 40),
        p("kinematic_viscosity", 1.25, "cSt", 100), p("flash_point", 66, "degC"), p("cloud_point", -5, "degC"),
        p("pour_point", -12, "degC"), p("cetane_number", 55, "-"), p("polyaromatics", 3, "wt%"),
        p("aromatics", 22, "wt%")], [d86([[0, 185], [10, 215], [50, 275], [90, 340], [95, 352], [100, 362]])]),
    mat("kerosene", "Hydrotreated kerosene (sample)", "blendstock", [
        p("density", 800, "kg/m3", 15, 0.5), p("sulfur", 5, "mg/kg"), p("kinematic_viscosity", 1.3, "cSt", 40),
        p("kinematic_viscosity", 0.75, "cSt", 100), p("flash_point", 45, "degC"), p("cloud_point", -40, "degC"),
        p("pour_point", -50, "degC"), p("freeze_point", -52, "degC"), p("cetane_number", 45, "-"),
        p("polyaromatics", 1, "wt%"), p("aromatics", 18, "wt%")],
        [d86([[0, 155], [10, 170], [50, 200], [90, 240], [95, 250], [100, 265]])]),
    mat("hdt_lco", "Hydrotreated LCO (sample)", "blendstock", [
        p("density", 900, "kg/m3", 15, 0.8), p("sulfur", 15, "mg/kg"), p("kinematic_viscosity", 2.8, "cSt", 40),
        p("kinematic_viscosity", 1.1, "cSt", 100), p("flash_point", 70, "degC"), p("cloud_point", -10, "degC"),
        p("pour_point", -18, "degC"), p("cetane_number", 30, "-"), p("polyaromatics", 12, "wt%"),
        p("aromatics", 55, "wt%")], [d86([[0, 200], [10, 225], [50, 265], [90, 330], [95, 345], [100, 355]])]),
]

FUEL_OIL = [
    mat("ls_atres", "Low-sulfur atmospheric residue (sample)", "intermediate", [
        p("density", 950, "kg/m3", 15), p("sulfur", 0.8, "wt%"), p("kinematic_viscosity", 800, "cSt", 50),
        p("kinematic_viscosity", 65, "cSt", 100), p("flash_point", 120, "degC"), p("pour_point", 21, "degC"),
        p("micro_carbon_residue", 8, "wt%"), p("vanadium", 30, "mg/kg"), p("nickel", 15, "mg/kg"),
        p("sodium", 10, "mg/kg"), p("ash_content", 0.03, "wt%"), p("asphaltenes", 4, "wt%"),
        p("solubility_blending_number", 110, "-"), p("insolubility_number", 50, "-"), p("tan", 0.3, "mgKOH/g"),
        p("water_content", 0.1, "vol%"), p("sediment", 0.02, "wt%")]),
    mat("hdt_vgo", "Hydrotreated VGO (sample)", "intermediate", [
        p("density", 905, "kg/m3", 15), p("sulfur", 0.08, "wt%"), p("kinematic_viscosity", 25, "cSt", 50),
        p("kinematic_viscosity", 6, "cSt", 100), p("flash_point", 180, "degC"), p("pour_point", 30, "degC"),
        p("micro_carbon_residue", 0.3, "wt%"), p("vanadium", 0.5, "mg/kg"), p("nickel", 0.5, "mg/kg"),
        p("sodium", 1, "mg/kg"), p("ash_content", 0.005, "wt%"), p("asphaltenes", 0.1, "wt%"),
        p("solubility_blending_number", 80, "-"), p("insolubility_number", 0, "-"), p("tan", 0.05, "mgKOH/g"),
        p("water_content", 0.05, "vol%"), p("sediment", 0.01, "wt%")]),
    mat("cutter_lco", "LCO cutter stock (sample)", "blendstock", [
        p("density", 930, "kg/m3", 15), p("sulfur", 0.3, "wt%"), p("kinematic_viscosity", 3.0, "cSt", 40),
        p("kinematic_viscosity", 1.2, "cSt", 100), p("flash_point", 75, "degC"), p("pour_point", -15, "degC"),
        p("micro_carbon_residue", 0.1, "wt%"), p("vanadium", 0.1, "mg/kg"), p("nickel", 0.1, "mg/kg"),
        p("sodium", 0.5, "mg/kg"), p("ash_content", 0.001, "wt%"), p("asphaltenes", 0.0, "wt%"),
        p("solubility_blending_number", 140, "-"), p("insolubility_number", 0, "-"), p("tan", 0.05, "mgKOH/g"),
        p("water_content", 0.02, "vol%"), p("sediment", 0.005, "wt%")]),
]


def pcurve(prop, unit, points, t=None):
    return {"property": prop, "basis": "volume", "unit": unit, "points": points, "temperature": t,
            "quality": "assumed", "source": SRC}


CRUDES = [
    mat("light_crude", "Light sweet crude (sample assay)", "crude_oil", [
        p("api_gravity", 38.0, "-"), p("sulfur", 0.45, "wt%"), p("kinematic_viscosity", 4.0, "cSt", 40),
        p("pour_point", -15, "degC"), p("salt_content", 10, "PTB"), p("water_content", 0.1, "vol%"),
        p("tan", 0.1, "mgKOH/g"), p("vanadium", 5, "mg/kg"), p("nickel", 3, "mg/kg"), p("asphaltenes", 0.8, "wt%"),
        p("solubility_blending_number", 60, "-"), p("insolubility_number", 20, "-")],
        [tbp([[0, 0], [5, 45], [10, 80], [20, 130], [30, 180], [40, 230], [50, 285], [60, 340], [70, 400], [80, 480],
              [90, 580]])], role="feed",
        pcurves=[pcurve("sulfur", "wt%", [[2, 0.0016], [10, 0.004], [20, 0.016], [30, 0.0479], [40, 0.1199], [50, 0.2397], [60, 0.3995], [70, 0.5593], [80, 0.7591], [90, 1.1187], [97, 1.5182]])]),
    mat("heavy_sour_crude", "Heavy sour crude (sample assay)", "crude_oil", [
        p("api_gravity", 22.0, "-"), p("sulfur", 3.0, "wt%"), p("kinematic_viscosity", 250, "cSt", 40),
        p("pour_point", -5, "degC"), p("salt_content", 25, "PTB"), p("water_content", 0.3, "vol%"),
        p("tan", 0.3, "mgKOH/g"), p("vanadium", 150, "mg/kg"), p("nickel", 45, "mg/kg"),
        p("asphaltenes", 7, "wt%"), p("solubility_blending_number", 95, "-"), p("insolubility_number", 45, "-")],
        [tbp([[0, 30], [5, 110], [10, 160], [20, 240], [30, 310], [40, 375], [50, 440], [60, 510], [70, 580]])],
        role="feed",
        pcurves=[pcurve("sulfur", "wt%", [[3, 0.05], [10, 0.3], [20, 1.2], [30, 2.0], [40, 2.6], [50, 3.0], [60, 3.5],
                                          [70, 4.0], [85, 5.2]]),
                 pcurve("vanadium", "mg/kg", [[5, 0.001], [25, 0.01], [40, 0.3], [55, 4], [65, 35], [75, 220],
                                              [90, 520]]),
                 pcurve("nickel", "mg/kg", [[5, 0.001], [25, 0.005], [40, 0.1], [55, 1.5], [65, 11], [75, 65],
                                            [90, 160]])]),
]

BLENDS = [
    {"id": "gasoline_pool", "name": "Gasoline pool (sample recipe)", "components": [
        {"material": "reformate", "amount": 35, "unit": "vol%"}, {"material": "fcc_gasoline", "amount": 30, "unit": "vol%"},
        {"material": "alkylate", "amount": 20, "unit": "vol%"}, {"material": "isomerate", "amount": 8, "unit": "vol%"},
        {"material": "n_butane", "amount": 2, "unit": "vol%"}, {"material": "mtbe", "amount": 5, "unit": "vol%"}],
     "spec": "en228_gasoline"},
    {"id": "diesel_pool", "name": "Diesel pool (sample recipe)", "components": [
        {"material": "ulsd", "amount": 80, "unit": "vol%"}, {"material": "kerosene", "amount": 12, "unit": "vol%"},
        {"material": "hdt_lco", "amount": 8, "unit": "vol%"}], "spec": "en590_diesel"},
    {"id": "vlsfo", "name": "VLSFO 0.5 % S (sample recipe)", "components": [
        {"material": "ls_atres", "amount": 50, "unit": "wt%"}, {"material": "hdt_vgo", "amount": 35, "unit": "wt%"},
        {"material": "cutter_lco", "amount": 15, "unit": "wt%"}], "spec": "iso8217_rmg380"},
    {"id": "crude_blend", "name": "Crude blend 60/40 (sample)", "components": [
        {"material": "light_crude", "amount": 60, "unit": "vol%"},
        {"material": "heavy_sour_crude", "amount": 40, "unit": "vol%"}]},
]

NETWORK = {
    "name": "Sample hydroskimming refinery (illustrative flows, kg/h)",
    "nodes": [
        {"id": "crude_receipt", "name": "Crude receipt", "type": "receipt"},
        {"id": "h2_import", "name": "Hydrogen import", "type": "receipt"},
        {"id": "crude_tank", "name": "Crude tankage", "type": "tank", "inventory_change": -5000, "inventory_std": 2000},
        {"id": "cdu", "name": "Crude distillation unit", "type": "unit"},
        {"id": "nht", "name": "Naphtha hydrotreater", "type": "unit"},
        {"id": "reformer", "name": "Catalytic reformer", "type": "unit"},
        {"id": "dht", "name": "Diesel hydrotreater", "type": "unit"},
        {"id": "fg_header", "name": "Fuel-gas header", "type": "header"},
        {"id": "sru", "name": "Sulfur recovery unit", "type": "unit"},
        {"id": "gasoline_blender", "name": "Gasoline blender", "type": "blender"},
        {"id": "terminal", "name": "Product terminal", "type": "dispatch"},
        {"id": "furnaces", "name": "Furnaces & boilers", "type": "combustion"},
        {"id": "flare", "name": "Flare", "type": "flare"},
        {"id": "sulfur_yard", "name": "Sulfur dispatch", "type": "dispatch"},
    ],
    "streams": [
        {"id": "crude_in", "name": "Crude receipts", "source": "crude_receipt", "target": "crude_tank", "role": "feed", "mass_flow": 400000, "composition": {"sulfur": 1.2}},
        {"id": "crude_charge", "name": "CDU charge", "source": "crude_tank", "target": "cdu", "role": "intermediate", "mass_flow": 404500},
        {"id": "cdu_gas", "name": "CDU off-gas", "source": "cdu", "target": "fg_header", "role": "intermediate", "mass_flow": None},
        {"id": "naphtha", "name": "Naphtha", "source": "cdu", "target": "nht", "role": "intermediate", "mass_flow": 72000},
        {"id": "kero_diesel", "name": "Kero + diesel", "source": "cdu", "target": "dht", "role": "intermediate", "mass_flow": 150000},
        {"id": "atres", "name": "Atmospheric residue", "source": "cdu", "target": "terminal", "role": "product", "mass_flow": 180000, "composition": {"sulfur": 1.40}},
        {"id": "h2_to_dht", "name": "H2 to DHT", "source": "h2_import", "target": "dht", "role": "feed", "mass_flow": 900, "composition": {"sulfur": 0.0}},
        {"id": "nht_out", "name": "HT naphtha", "source": "nht", "target": "reformer", "role": "intermediate", "mass_flow": 71500},
        {"id": "nht_gas", "name": "NHT off-gas", "source": "nht", "target": "fg_header", "role": "intermediate", "mass_flow": 500},
        {"id": "reformate", "name": "Reformate", "source": "reformer", "target": "gasoline_blender", "role": "blend_component", "mass_flow": 62000},
        {"id": "ref_gas", "name": "Reformer gas (H2-rich)", "source": "reformer", "target": "fg_header", "role": "intermediate", "mass_flow": 9600},
        {"id": "gasoline", "name": "Gasoline", "source": "gasoline_blender", "target": "terminal", "role": "product", "mass_flow": 62100, "composition": {"sulfur": 0.0005}},
        {"id": "diesel", "name": "ULSD", "source": "dht", "target": "terminal", "role": "product", "mass_flow": 147500, "composition": {"sulfur": 0.0008}},
        {"id": "acid_gas", "name": "Acid gas", "source": "dht", "target": "sru", "role": "intermediate", "mass_flow": 2400},
        {"id": "dht_gas", "name": "DHT off-gas", "source": "dht", "target": "fg_header", "role": "intermediate", "mass_flow": 1000},
        {"id": "sulfur", "name": "Liquid sulfur", "source": "sru", "target": "sulfur_yard", "role": "product", "mass_flow": 2250, "composition": {"sulfur": 99.9}},
        {"id": "sru_tail", "name": "SRU tail gas", "source": "sru", "target": "furnaces", "role": "fuel", "mass_flow": 150, "composition": {"sulfur": 1.0}},
        {"id": "fuel_gas", "name": "Fuel gas to furnaces", "source": "fg_header", "target": "furnaces", "role": "fuel", "mass_flow": 12800, "composition": {"sulfur": 0.001}},
        {"id": "flaring", "name": "Flare", "source": "fg_header", "target": "flare", "role": "flare", "mass_flow": 300, "composition": {"sulfur": 0.01}},
    ],
}

payload = {
    "disclaimer": "Illustrative sample data for demonstration and automated tests. NOT measured data.",
    "materials": GASOLINE + DIESEL + FUEL_OIL + CRUDES,
    "blends": BLENDS,
    "network": NETWORK,
}
OUT.write_text(json.dumps(payload, indent=1))
print(f"wrote {len(payload['materials'])} materials to {OUT}")
