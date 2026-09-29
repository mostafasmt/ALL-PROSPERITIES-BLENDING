"""Build the pure-component reference database (src/apb/data/components.json).

Data are extracted from the open-source ``chemicals`` library (C. Bell et al.),
which compiles critically evaluated sources. For every field the source
method reported by ``chemicals`` is stored alongside the value, so each number
in the engine can be traced to its origin:

* Tc, Pc, ω            - chemicals default (CoolProp HEOS / IUPAC / CRC / PSRK ...)
* Tb, Tm               - chemicals default (CRC, Common Chemistry, ...)
* ΔHf°(ig), S°(ig)     - Active Thermochemical Tables (ATcT) where available, else CRC / API TDB
* ΔGf°(ig)             - computed from ΔHf° and S° of the compound and of the elements in
                         their standard states (Gibbs formation)
* Cp°(ig) polynomial   - Poling, Prausnitz & O'Connell, The Properties of Gases and Liquids (5th ed.)
* HHV / LHV            - computed from ΔHf° with chemicals.combustion (products H2O(l)/H2O(g), CO2, SO2, N2)
* LFL / UFL / flash / AIT - IEC 60079-20-1 / NFPA 497 as reported by chemicals.safety
* liquid density 15 °C - DIPPR 105 correlation (Perry's Handbook, 8th ed.) where 15 °C is within range

Run:  python scripts/build_component_db.py   (requires the 'reference' extra)
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import chemicals
from chemicals import (
    Hfg,
    Hfg_methods,
    Pc,
    Pc_methods,
    S0g,
    S0g_methods,
    Tb,
    Tb_methods,
    Tc,
    Tc_methods,
    Tm,
    Tm_methods,
    omega,
    omega_methods,
)
from chemicals.combustion import combustion_data
from chemicals.dippr import EQ105
from chemicals.elements import molecular_weight, simple_formula_parser
from chemicals.heat_capacity import Cp_data_Poling
from chemicals.identifiers import search_chemical
from chemicals.reaction import S0s
from chemicals.safety import LFL, UFL, T_autoignition, T_autoignition_methods, T_flash, T_flash_methods
from chemicals.volume import rho_data_Perry_8E_105_l

OUT = Path(__file__).resolve().parents[1] / "src" / "apb" / "data" / "components.json"

# (id, CAS, display name, phase at 15 °C/1 atm, formula override)
COMPONENTS = [
    ("H2", "1333-74-0", "Hydrogen", "gas"), ("N2", "7727-37-9", "Nitrogen", "gas"),
    ("O2", "7782-44-7", "Oxygen", "gas"), ("Ar", "7440-37-1", "Argon", "gas"),
    ("CO", "630-08-0", "Carbon monoxide", "gas"), ("CO2", "124-38-9", "Carbon dioxide", "gas"),
    ("H2O", "7732-18-5", "Water", "liquid"), ("H2S", "7783-06-4", "Hydrogen sulfide", "gas"),
    ("SO2", "7446-09-5", "Sulfur dioxide", "gas"), ("SO3", "7446-11-9", "Sulfur trioxide", "gas"),
    ("COS", "463-58-1", "Carbonyl sulfide", "gas"), ("CS2", "75-15-0", "Carbon disulfide", "liquid"),
    ("NH3", "7664-41-7", "Ammonia", "gas"), ("CH4", "74-82-8", "Methane", "gas"),
    ("C2H6", "74-84-0", "Ethane", "gas"), ("C3H8", "74-98-6", "Propane", "gas"),
    ("nC4H10", "106-97-8", "n-Butane", "gas"), ("iC4H10", "75-28-5", "Isobutane", "gas"),
    ("nC5H12", "109-66-0", "n-Pentane", "liquid"), ("iC5H12", "78-78-4", "Isopentane", "liquid"),
    ("nC6H14", "110-54-3", "n-Hexane", "liquid"), ("nC7H16", "142-82-5", "n-Heptane", "liquid"),
    ("nC8H18", "111-65-9", "n-Octane", "liquid"), ("iC8H18", "540-84-1", "Isooctane (2,2,4-trimethylpentane)",
                                                    "liquid"),
    ("nC10H22", "124-18-5", "n-Decane", "liquid"), ("nC12H26", "112-40-3", "n-Dodecane", "liquid"),
    ("nC16H34", "544-76-3", "n-Hexadecane (cetane)", "liquid"),
    ("C2H4", "74-85-1", "Ethylene", "gas"), ("C3H6", "115-07-1", "Propylene", "gas"),
    ("1-C4H8", "106-98-9", "1-Butene", "gas"), ("iC4H8", "115-11-7", "Isobutylene", "gas"),
    ("C4H6", "106-99-0", "1,3-Butadiene", "gas"),
    ("C6H6", "71-43-2", "Benzene", "liquid"), ("C7H8", "108-88-3", "Toluene", "liquid"),
    ("EB", "100-41-4", "Ethylbenzene", "liquid"), ("pX", "106-42-3", "p-Xylene", "liquid"),
    ("oX", "95-47-6", "o-Xylene", "liquid"), ("mX", "108-38-3", "m-Xylene", "liquid"),
    ("C6H12", "110-82-7", "Cyclohexane", "liquid"), ("MCH", "108-87-2", "Methylcyclohexane", "liquid"),
    ("C10H8", "91-20-3", "Naphthalene", "solid"),
    ("MeOH", "67-56-1", "Methanol", "liquid"), ("EtOH", "64-17-5", "Ethanol", "liquid"),
    ("MTBE", "1634-04-4", "Methyl tert-butyl ether", "liquid"),
    ("ETBE", "637-92-3", "Ethyl tert-butyl ether", "liquid"),
    ("C4H4S", "110-02-1", "Thiophene", "liquid"), ("DBT", "132-65-0", "Dibenzothiophene", "solid"),
    ("CH3SH", "74-93-1", "Methyl mercaptan", "gas"), ("C2H5SH", "75-08-1", "Ethyl mercaptan", "liquid"),
    ("MEA", "141-43-5", "Monoethanolamine", "liquid"), ("MDEA", "105-59-9", "Methyldiethanolamine", "liquid"),
    ("S", "7704-34-9", "Sulfur (rhombic, standard state)", "solid"),
    ("C", "7440-44-0", "Carbon (graphite, standard state)", "solid"),
    ("S2", "23550-45-0", "Disulfur (vapour)", "gas"), ("S8", "10544-50-0", "Octasulfur (vapour)", "gas"),
]
STANDARD_STATE_ELEMENTS = {"S", "C"}

# Elements in their standard reference states: (CAS, S°298 J/mol/K) are taken from chemicals.
ELEMENT_REF = {"H": ("1333-74-0", "g", 0.5), "O": ("7782-44-7", "g", 0.5), "N": ("7727-37-9", "g", 0.5),
               "C": ("7440-44-0", "s", 1.0), "S": ("7704-34-9", "s", 1.0), "Ar": ("7440-37-1", "g", 1.0)}


def _safe(fn, *a, **k):
    try:
        v = fn(*a, **k)
    except Exception:
        return None
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return None
    return v


def _first(methods_fn, cas):
    try:
        m = methods_fn(cas)
        return m[0] if m else None
    except Exception:
        return None


def element_s0() -> dict[str, float]:
    out = {}
    for el, (cas, ph, _) in ELEMENT_REF.items():
        out[el] = S0g(cas) if ph == "g" else S0s(cas)
    return out


def main() -> None:
    s0_el = element_s0()
    rows = []
    for cid, cas, name, phase in COMPONENTS:
        meta = search_chemical(cas)
        formula = meta.formula
        atoms = simple_formula_parser(formula)
        mw = molecular_weight(atoms)
        rec: dict = {"id": cid, "cas": cas, "name": name, "formula": formula, "phase_stp": phase,
                     "mw": round(mw, 5), "sources": {"mw": "IUPAC atomic weights (chemicals.elements)"}}
        for key, fn, mfn in (("tc", Tc, Tc_methods), ("pc", Pc, Pc_methods), ("omega", omega, omega_methods),
                             ("tb", Tb, Tb_methods), ("tm", Tm, Tm_methods)):
            v = _safe(fn, cas)
            rec[key] = v
            rec["sources"][key] = _first(mfn, cas) if v is not None else None
        hf = _safe(Hfg, cas)
        s0 = _safe(S0g, cas)
        rec["hf_ig_298"] = hf
        rec["sources"]["hf_ig_298"] = _first(Hfg_methods, cas) if hf is not None else None
        rec["s0_ig_298"] = s0
        rec["sources"]["s0_ig_298"] = _first(S0g_methods, cas) if s0 is not None else None
        gf = None
        if hf is not None and s0 is not None and all(el in ELEMENT_REF for el in atoms):
            # H2, O2, N2 reference states: S°(X2) is per mole of X2 -> per atom factor 1/2
            s_el = sum(n * (s0_el[el] / 2.0 if ELEMENT_REF[el][2] == 0.5 else s0_el[el]) for el, n in atoms.items())
            gf = hf - 298.15 * (s0 - s_el)
        rec["gf_ig_298"] = gf
        rec["sources"]["gf_ig_298"] = "computed: ΔGf = ΔHf - T(S° - Σ S°elements)" if gf is not None else None
        if cas in Cp_data_Poling.index:
            r = Cp_data_Poling.loc[cas]
            if not any(math.isnan(float(r[k])) for k in ("a0", "a1", "a2", "a3", "a4")):
                rec["cp_ig_poling"] = {"tmin": float(r["Tmin"]), "tmax": float(r["Tmax"]),
                                       "a": [float(r[k]) for k in ("a0", "a1", "a2", "a3", "a4")]}
                rec["sources"]["cp_ig_poling"] = "Poling, Prausnitz & O'Connell (2001), Cp/R polynomial"
        if hf is not None and cid not in ("H2O", "CO2", "SO2", "SO3", "N2", "O2", "Ar"):
            try:
                cd = combustion_data(formula, Hf=hf)
                if cd.HHV is not None and cd.HHV < 0:
                    hhv = -cd.HHV / mw / 1000.0  # MJ/kg
                    n_h2o = cd.stoichiometry.get("H2O", 0.0)
                    lhv = hhv - n_h2o * 44.004 / mw  # ΔHvap(H2O, 25 °C) = 44.004 kJ/mol -> MJ/kg
                    rec["hhv"], rec["lhv"] = round(hhv, 4), round(lhv, 4)
                    rec["sources"]["hhv"] = rec["sources"]["lhv"] = ("computed from ΔHf° (chemicals.combustion); "
                                                                     "LHV with ΔHvap(H2O,25 °C) = 44.004 kJ/mol")
            except Exception:
                pass
        for key, fn, mfn in (("lfl", LFL, None), ("ufl", UFL, None), ("flash_point", T_flash, T_flash_methods),
                             ("autoignition", T_autoignition, T_autoignition_methods)):
            v = _safe(fn, CASRN=cas)
            rec[key] = v
            rec["sources"][key] = ("chemicals.safety (IEC 60079-20-1 / NFPA 497)" if mfn is None else _first(mfn, cas)) \
                if v is not None else None
        rho = None
        if cas in rho_data_Perry_8E_105_l.index:
            r = rho_data_Perry_8E_105_l.loc[cas]
            if float(r["Tmin"]) <= 288.15 <= float(r["Tmax"]):
                # EQ105 returns mol/m3 -> x g/mol / 1000 = kg/m3
                rho = EQ105(288.15, float(r["C1"]), float(r["C2"]), float(r["C3"]), float(r["C4"])) * mw / 1000.0
        rec["liquid_density_15c"] = None if rho is None else round(rho, 2)
        rec["sources"]["liquid_density_15c"] = ("DIPPR 105, Perry's Chemical Engineers' Handbook 8th ed. "
                                                "(saturated liquid)") if rho is not None else None
        if cid in STANDARD_STATE_ELEMENTS:  # condensed elements in their standard state: ΔHf = ΔGf = 0
            rec["hf_ig_298"] = rec["gf_ig_298"] = None
            rec["hf_298"] = rec["gf_298"] = 0.0
            rec["sources"]["hf_298"] = rec["sources"]["gf_298"] = "standard reference state (definition)"
            rec["sources"]["hf_ig_298"] = rec["sources"]["gf_ig_298"] = rec["sources"]["s0_ig_298"] = None
            rec["s0_ig_298"] = None
            rec["phase_ref"] = "solid"
            rec["cp_ig_poling"] = None
            for k in ("tc", "pc", "omega", "hhv", "lhv", "lfl", "ufl"):
                rec[k] = None
                rec["sources"][k] = None
        rows.append(rec)
    payload = {"generated_with": f"chemicals {chemicals.__version__}",
               "units": {"mw": "g/mol", "tc": "K", "pc": "Pa", "tb": "K", "tm": "K", "hf_ig_298": "J/mol",
                         "gf_ig_298": "J/mol", "s0_ig_298": "J/(mol*K)", "cp_ig_poling": "Cp/R = Σ a_k T^k (K)",
                         "hhv": "MJ/kg", "lhv": "MJ/kg", "lfl": "mole fraction", "ufl": "mole fraction",
                         "flash_point": "K", "autoignition": "K", "liquid_density_15c": "kg/m3"},
               "components": rows}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False))
    print(f"wrote {len(rows)} components to {OUT}")


if __name__ == "__main__":
    main()
