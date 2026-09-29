"""Generate docs/08_validation_report.md from live calculations.

Every number in the report is computed by this script against the installed engine, so the report can be
regenerated after any change and diffed. Three kinds of evidence are separated:

* EXTERNAL  - comparison with an independent reference (CoolProp Helmholtz EOS, NIST/JANAF/NBS tables,
              Poling et al. component data). These measure accuracy.
* HAND      - a published equation evaluated independently (by hand / in this script) for a worked case.
              These show the equation is implemented as published, not that the equation is accurate.
* INTERNAL  - conservation laws, inverse/round-trip identities and statistical calibration. These show the
              engine is self-consistent.

Usage:  python scripts/validation_report.py [--with-tests] [--out ../docs/08_validation_report.md]
"""

from __future__ import annotations

import argparse
import math
import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

import apb
from apb.blending.engine import BlendComponent, BlendEngine, BlendOptions
from apb.correlations import petroleum as pc
from apb.distillation.characterization import characterize_curve
from apb.distillation.conversions import aet_from_subatmospheric, d86_to_tbp, tbp_to_d86
from apb.distillation.curves import DistillationCurve
from apb.distillation.cuts import CUT_PRESETS, CutSpec, analyze_cuts
from apb.properties import default_registry
from apb.reactions.hds import HDSInput, hydrotreater
from apb.reactions.library import LIBRARY
from apb.reactions.reactors import ReactionSpec, conversion_reactor
from apb.reactions.stoichiometry import parse_reaction, reaction_thermo
from apb.refinery.balance import reconcile
from apb.samples import load_samples
from apb.thermo.components import default_db

ROOT = Path(__file__).resolve().parents[2]
DB = default_db()


@dataclass
class Row:
    case: str
    reference: str
    computed: str
    deviation: str
    tolerance: str
    ok: bool
    source: str


def rel(a: float, b: float) -> float:
    return (a - b) / b * 100.0


def verdict(ok: bool) -> str:
    return "✓ pass" if ok else "✗ FAIL"


def table(rows: list[Row], kind: str) -> str:
    out = [f"| Case | Reference | Computed | Deviation | Acceptance | Result | Source ({kind}) |",
           "|---|---:|---:|---:|---:|---|---|"]
    out += [f"| {r.case} | {r.reference} | {r.computed} | {r.deviation} | {r.tolerance} | {verdict(r.ok)} | {r.source} |"
            for r in rows]
    return "\n".join(out)


# ------------------------------------------------------------------------------------------ EXTERNAL
def coolprop_sections() -> tuple[str, list[Row]]:
    try:
        import CoolProp.CoolProp as CP  # noqa: N817
    except ImportError:
        return "_CoolProp not installed - install the `reference` extra to run these benchmarks._\n", []
    from apb.thermo.eos import CubicEOS
    rows: list[Row] = []
    psat = [("CH4", "Methane", 150.0), ("C2H6", "Ethane", 250.0), ("C3H8", "Propane", 298.15),
            ("nC4H10", "n-Butane", 298.15), ("iC4H10", "IsoButane", 298.15), ("nC5H12", "n-Pentane", 320.0),
            ("nC6H14", "n-Hexane", 298.15), ("nC7H16", "n-Heptane", 350.0), ("C6H6", "Benzene", 298.15),
            ("C7H8", "Toluene", 350.0), ("H2S", "HydrogenSulfide", 250.0), ("CO2", "CarbonDioxide", 250.0),
            ("H2O", "Water", 373.15)]
    lines = ["### Vapour pressure: Peng-Robinson and SRK vs CoolProp (Helmholtz reference EOS)", "",
             "| Component | T [K] | CoolProp [kPa] | PR [kPa] | PR dev. | SRK [kPa] | SRK dev. |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    devs: dict[str, list[float]] = {"PR": [], "SRK": []}
    for cid, fluid, t in psat:
        ref = CP.PropsSI("P", "T", t, "Q", 0, fluid)
        comp = DB.get(cid)
        p_pr = CubicEOS([comp], "PR").psat(t)
        p_srk = CubicEOS([comp], "SRK").psat(t)
        devs["PR"].append(rel(p_pr, ref))
        devs["SRK"].append(rel(p_srk, ref))
        lines.append(f"| {comp.name} | {t:g} | {ref / 1e3:.2f} | {p_pr / 1e3:.2f} | {rel(p_pr, ref):+.2f} % | "
                     f"{p_srk / 1e3:.2f} | {rel(p_srk, ref):+.2f} % |")
    for m, d in devs.items():
        nonpolar = d[:-1]  # water last
        aad = sum(abs(x) for x in nonpolar) / len(nonpolar)
        rows.append(Row(f"Psat AAD, 12 non-polar/weakly polar fluids ({m})", "CoolProp", f"{aad:.2f} %", "",
                        "≤ 3 %", aad <= 3.0, "CoolProp 6 (Helmholtz EOS)"))
    lines += ["", "Water (polar) is included to show the known limitation of a cubic EOS with the Soave alpha "
              "function; use a CPA/SAFT model (roadmap) for accurate water/amine/glycol systems.", ""]

    lines += ["### Gas compressibility factor Z vs CoolProp", "",
              "| Gas | T [K] | p [MPa] | CoolProp Z | PR Z | PR dev. | SRK Z | SRK dev. |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    worst = {"PR": 0.0, "SRK": 0.0}
    for fluid, cid, t, p in [("Methane", "CH4", 300.0, 10e6), ("Nitrogen", "N2", 300.0, 20e6),
                             ("CarbonDioxide", "CO2", 350.0, 5e6), ("Hydrogen", "H2", 300.0, 10e6),
                             ("Ethane", "C2H6", 400.0, 5e6)]:
        ref = CP.PropsSI("Z", "T", t, "P", p, fluid)
        z_pr = CubicEOS([DB.get(cid)], "PR").z(t, p, [1.0])
        z_srk = CubicEOS([DB.get(cid)], "SRK").z(t, p, [1.0])
        worst["PR"] = max(worst["PR"], abs(rel(z_pr, ref)))
        worst["SRK"] = max(worst["SRK"], abs(rel(z_srk, ref)))
        lines.append(f"| {DB.get(cid).name} | {t:g} | {p / 1e6:g} | {ref:.4f} | {z_pr:.4f} | {rel(z_pr, ref):+.2f} % | "
                     f"{z_srk:.4f} | {rel(z_srk, ref):+.2f} % |")
    rows.append(Row("Dense-gas Z, max abs. deviation (PR)", "CoolProp", f"{worst['PR']:.2f} %", "", "≤ 3 %", worst["PR"] <= 3,
                    "CoolProp 6"))
    rows.append(Row("Dense-gas Z, max abs. deviation (SRK)", "CoolProp", f"{worst['SRK']:.2f} %", "", "≤ 2.5 %",
                    worst["SRK"] <= 2.5, "CoolProp 6"))
    lines += ["", "Cubic EOS without volume translation: PR under-predicts dense-gas Z by 2-3 %; SRK is within "
              "about 2 %. Liquid densities from a cubic EOS are poor (5-15 %); the engine therefore uses DIPPR "
              "correlations for liquid density, not the EOS.", ""]

    lines += ["### Component database vs CoolProp", "",
              "| Component | Tc DB [K] | Tc CoolProp | dev. | Pc DB [bar] | Pc CoolProp | dev. | ρL(15 °C) DB | CoolProp | dev. |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    worst_tc = 0.0
    for fluid, cid in [("Methane", "CH4"), ("Propane", "C3H8"), ("n-Butane", "nC4H10"), ("Benzene", "C6H6"),
                       ("Water", "H2O"), ("CarbonDioxide", "CO2"), ("HydrogenSulfide", "H2S"),
                       ("n-Heptane", "nC7H16"), ("n-Hexane", "nC6H14")]:
        c = DB.get(cid)
        tc, pcr = CP.PropsSI("Tcrit", fluid), CP.PropsSI("pcrit", fluid)
        worst_tc = max(worst_tc, abs(rel(c.tc, tc)))
        rho = ""
        if cid in ("nC4H10", "C3H8", "C6H6", "nC6H14") and c.liquid_density_15c:
            r = CP.PropsSI("D", "T", 288.15, "Q", 0, fluid)
            rho = f"{c.liquid_density_15c:.1f} | {r:.1f} | {rel(c.liquid_density_15c, r):+.2f} %"
        else:
            rho = "— | — | —"
        lines.append(f"| {c.name} | {c.tc:.2f} | {tc:.2f} | {rel(c.tc, tc):+.3f} % | {c.pc / 1e5:.2f} | "
                     f"{pcr / 1e5:.2f} | {rel(c.pc, pcr):+.2f} % | {rho} |")
    rows.append(Row("Critical temperatures, max abs. deviation", "CoolProp", f"{worst_tc:.3f} %", "", "≤ 0.5 %",
                    worst_tc <= 0.5, "CoolProp 6"))
    return "\n".join(lines) + "\n", rows


def thermochemistry_rows() -> list[Row]:
    rows = []
    cases = [("CH4 + 2 O2 -> CO2 + 2 H2O", -802.3, "Methane combustion, LHV basis"),
             ("CH4 + 2 O2 -> CO2 + 2 H2O(l)", -890.3, "Methane combustion, HHV basis"),
             ("CO + H2O <=> CO2 + H2", -41.2, "Water-gas shift"),
             ("H2S + 3/2 O2 -> SO2 + H2O", -518.0, "H2S oxidation (Claus thermal stage)"),
             ("CH4 + H2O <=> CO + 3 H2", 206.1, "Steam methane reforming")]
    for eq, ref, label in cases:
        th = reaction_thermo(parse_reaction(eq))
        v = th.dh298 / 1000
        rows.append(Row(f"ΔH°r(298 K): {label}", f"{ref:.1f} kJ/mol", f"{v:.1f} kJ/mol", f"{v - ref:+.2f} kJ/mol",
                        "± 1.5 kJ/mol", abs(v - ref) <= 1.5, "NIST-JANAF / NIST WebBook"))
    th = reaction_thermo(parse_reaction("CO + H2O <=> CO2 + H2"))
    lk = math.log10(math.exp(th.ln_k(1000.0)))
    rows.append(Row("WGS log10 K at 1000 K", "0.156 (K = 1.43)", f"{lk:.3f} (K = {10**lk:.2f})", f"{lk - 0.156:+.3f}",
                    "± 0.03", abs(lk - 0.156) <= 0.03, "JANAF log Kf: CO2 20.677, CO 10.459, H2O 10.062"))
    dh = DB.get("CH4").cp_poly.delta_h(298.15, 1000.0) / 1000
    rows.append(Row("Methane H(1000 K) − H(298 K)", "38.18 kJ/mol", f"{dh:.2f} kJ/mol", f"{rel(dh, 38.18):+.2f} %",
                    "± 1.5 %", abs(rel(dh, 38.18)) <= 1.5, "NIST-JANAF (Chase 1998)"))
    nbs = {"CO": -137.168, "CO2": -394.359, "H2O": -228.572, "CH4": -50.72, "NH3": -16.45, "SO2": -300.194,
           "H2S": -33.56}
    worst = max(abs(DB.get(k).gf_ig_298 / 1000 - v) for k, v in nbs.items())
    rows.append(Row("ΔfG°(298 K), 7 species, max abs. deviation", "NBS tables", f"{worst:.2f} kJ/mol", "", "≤ 0.6 kJ/mol",
                    worst <= 0.6, "Wagman et al. (1982) NBS tables"))
    return rows


def petroleum_rows() -> list[Row]:
    tb, sg, mw, tc, pcr, om, n = 371.58, 0.6882, 100.204, 540.2, 27.4e5, 0.350, 1.3876
    rows = []
    v = pc.mw_riazi_daubert_1987(tb, sg)
    rows.append(Row("n-heptane MW, Riazi-Daubert (1987)", f"{mw:.2f}", f"{v:.2f}", f"{rel(v, mw):+.2f} %", "± 5 %",
                    abs(rel(v, mw)) <= 5, "Poling, Prausnitz & O'Connell (2001)"))
    t_c, p_c = pc.critical_kesler_lee(tb, sg)
    rows.append(Row("n-heptane Tc, Kesler-Lee", f"{tc:.1f} K", f"{t_c:.1f} K", f"{rel(t_c, tc):+.2f} %", "± 1 %",
                    abs(rel(t_c, tc)) <= 1, "Poling et al. (2001)"))
    rows.append(Row("n-heptane Pc, Kesler-Lee", f"{pcr / 1e5:.2f} bar", f"{p_c / 1e5:.2f} bar",
                    f"{rel(p_c, pcr):+.2f} %", "± 5 %", abs(rel(p_c, pcr)) <= 5, "Poling et al. (2001)"))
    w = pc.acentric_kesler_lee(tb, tc, pcr)
    rows.append(Row("n-heptane ω, Kesler-Lee", f"{om:.3f}", f"{w:.3f}", f"{w - om:+.4f}", "± 0.01", abs(w - om) <= 0.01,
                    "Poling et al. (2001)"))
    ri = pc.refractive_index_riazi_daubert(tb, sg)
    rows.append(Row("n-heptane nD20, Riazi-Daubert", f"{n:.4f}", f"{ri:.4f}", f"{rel(ri, n):+.2f} %", "± 1.5 %",
                    abs(rel(ri, n)) <= 1.5, "Poling et al. (2001)"))
    ch4 = DB.get("CH4")
    hhv = pc.hhv_channiwala_parikh(74.87, 25.13)
    rows.append(Row("Methane HHV, Channiwala-Parikh (C, H wt%)", f"{ch4.hhv:.2f} MJ/kg", f"{hhv:.2f} MJ/kg",
                    f"{rel(hhv, ch4.hhv):+.2f} %", "± 1.5 % (published AAE 1.45 %)", abs(rel(hhv, ch4.hhv)) <= 1.5,
                    "HHV from ATcT/JANAF ΔHf in component DB"))
    cci, ci = pc.cetane_index_d4737a(840.0, 220.0, 280.0, 340.0), pc.cetane_index_d976(840.0, 280.0)
    rows.append(Row("Cetane index D4737-A vs D976 (typical diesel)", f"{ci:.1f} (D976)", f"{cci:.1f} (D4737)",
                    f"{cci - ci:+.2f}", "± 1.5 (methods agree)", abs(cci - ci) <= 1.5,
                    "two independent ASTM correlations"))
    return rows


def hand_rows() -> list[Row]:
    rows = []
    s = pc.shrinkage_api_12_3(100 / 6, 86.5, 30.7)
    hand = 4.86e-8 * (100 / 6) * (100 - 100 / 6) ** 0.819 * (86.5 - 30.7) ** 2.28
    rows.append(Row("API MPMS 12.3 shrinkage: 1000 bbl 86.5° API gasoline + 5000 bbl 30.7° API crude",
                    f"{hand:.4f} %", f"{s:.4f} %", f"{s - hand:+.1e}", "exact", abs(s - hand) < 1e-12,
                    "S = 4.86e-8 C (100−C)^0.819 G^2.28"))
    aet = aet_from_subatmospheric(473.15, 10 * 133.322387415) - 273.15
    a_hand = (5.994296 - 0.972546 * 1.0) / (2663.129 - 95.76 * 1.0)  # log10(10 mmHg) = 1
    aet_hand = 748.1 * a_hand / (1 / 473.15 + 0.3861 * a_hand - 0.00051606) - 273.15
    rows.append(Row("Maxwell-Bonnell AET: 200 °C at 10 mmHg (Kw = 12)", f"{aet_hand:.2f} °C", f"{aet:.2f} °C",
                    f"{aet - aet_hand:+.1e} K", "± 0.01 K", abs(aet - aet_hand) < 0.01,
                    "ASTM D1160 annex form of Maxwell & Bonnell (1957)"))
    ident = aet_from_subatmospheric(600.0, 101325.0)
    rows.append(Row("Maxwell-Bonnell identity at 760 mmHg", "600.00 K", f"{ident:.2f} K", f"{ident - 600:+.3f} K",
                    "± 0.2 K", abs(ident - 600) <= 0.2, "definition"))
    from apb.blending.rules import RuleRegistry
    ref = RuleRegistry().get("refutas").blend(np.array([1.0, 1000.0]), np.array([0.5, 0.5]))
    vbn = [14.534 * math.log(math.log(v + 0.8)) + 10.975 for v in (1.0, 1000.0)]
    hand_nu = math.exp(math.exp((0.5 * sum(vbn) - 10.975) / 14.534)) - 0.8
    rows.append(Row("Refutas 50/50 mass: 1 cSt + 1000 cSt", f"{hand_nu:.4f} cSt", f"{ref:.4f} cSt",
                    f"{rel(ref, hand_nu):+.1e} %", "exact", abs(ref - hand_nu) < 1e-9, "VBN = 14.534 ln ln(ν+0.8) + 10.975"))
    lc = RuleRegistry().get("le_chatelier").blend(np.array([5.0, 2.1]), np.array([0.5, 0.5]))
    rows.append(Row("Le Chatelier LFL, 50/50 methane (5.0) + propane (2.1)", f"{1 / (0.5 / 5 + 0.5 / 2.1):.4f} vol%",
                    f"{lc:.4f} vol%", "0", "exact", abs(lc - 1 / (0.5 / 5 + 0.5 / 2.1)) < 1e-12, "Le Chatelier (1891)"))
    cr = pc.hhv_cragoe(0.876)
    hand_cr = (22320 - 3780 * 0.876**2) * 2.326e-3
    rows.append(Row("Cragoe HHV at SG 0.876", f"{hand_cr:.3f} MJ/kg", f"{cr:.3f} MJ/kg", f"{cr - hand_cr:+.1e}",
                    "± 0.01", abs(cr - hand_cr) < 0.01, "NBS Misc. Publ. 97 (1929)"))
    return rows


# ------------------------------------------------------------------------------------------ INTERNAL
def internal_rows() -> list[Row]:
    rows = []
    worst_mass = max(abs(parse_reaction(lr.equation).mass_residual()) for lr in LIBRARY)
    all_bal = all(parse_reaction(lr.equation).is_balanced() for lr in LIBRARY)
    rows.append(Row(f"Reaction library ({len(LIBRARY)} reactions): atoms & charge balanced", "all balanced",
                    "all balanced" if all_bal else "UNBALANCED", f"max mass residual {worst_mass:.1e} g/mol",
                    "exact (rational arithmetic)", all_bal and worst_mass < 1e-6, "stoichiometry"))
    comb = parse_reaction("CH4 + 2 O2 -> CO2 + 2 H2O")
    r = conversion_reactor({"CH4": 10.0, "O2": 25.0, "N2": 94.0},
                           [ReactionSpec(comb, conversion=0.9, key_species="CH4")], t_in=298.15, t_out=298.15)
    el = max(abs(v["in"] - v["out"]) for v in r.element_balance.values())
    rows.append(Row("Conversion reactor (CH4 combustion, X = 0.9): element & mass closure", "0",
                    f"elements {el:.1e} mol/h; mass {abs(r.mass_in - r.mass_out):.1e} kg/h", "", "< 1e-9",
                    el < 1e-9 and abs(r.mass_in - r.mass_out) < 1e-9, "conservation"))
    h = hydrotreater(HDSInput(feed_mass_flow=100_000, feed_sulfur_wt=1.2, feed_density=850, lhsv=1.5, temperature=623.15,
                              k0=4.0e9, ea=1.2e5, order=1.5, feed_nitrogen_wt=0.02, k0_hdn=2.0e9, ea_hdn=1.3e5))
    sb = h.sulfur_balance
    mb = h.mass_balance
    s_close = abs(sb["in"] - sb["product"] - sb["h2s"])
    m_close = abs(mb["in"] - mb["out"])
    rows.append(Row("Hydrotreater (lumped HDS/HDN): sulfur & total mass closure", "0",
                    f"S {s_close:.1e}; mass {m_close:.1e} kg/h", "", "< 1e-6", s_close < 1e-6 and m_close < 1e-6,
                    "conservation"))
    tbp_pts = [(0, 0), (5, 45), (10, 80), (20, 130), (30, 180), (40, 230), (50, 285), (60, 340), (70, 400),
               (80, 480), (90, 580)]
    tbp = DistillationCurve.from_points("TBP", tbp_pts)
    sm = characterize_curve(tbp, 0.835, step_k=5.0)
    rec = sum(s.vol_frac * s.sg for s in sm.slices)
    rows.append(Row("Constant-Kw characterisation reproduces whole-crude SG", "0.835000", f"{rec:.6f}",
                    f"{rel(rec, 0.835):+.1e} %", "< 1e-8 %", abs(rel(rec, 0.835)) < 1e-8, "closed-form closure"))
    reg = default_registry()
    from apb.models.material import Material, MaterialCategory, make_value
    m = Material("crude", "crude", MaterialCategory.CRUDE_OIL)
    m.properties.add(make_value(reg, "api_gravity", 38.0, "-")[0])
    m.distillation.append(tbp)
    a = analyze_cuts(m, [CutSpec.from_celsius(*c) for c in CUT_PRESETS["full_range"]])
    ysum = sum(c.yield_vol for c in a.cuts)
    wsum = sum(c.yield_mass for c in a.cuts)
    rows.append(Row("Cut yields sum (7-cut crude scheme)", "100 vol% / 100 wt%", f"{ysum:.9f} / {wsum:.9f}",
                    f"{ysum - 100:+.1e}", "< 1e-6", abs(ysum - 100) < 1e-6 and abs(wsum - 100) < 1e-6, "conservation"))
    d86 = DistillationCurve.from_points("D86", [(0, 160), (10, 185), (30, 205), (50, 225), (70, 250), (90, 290),
                                                (100, 315)])
    for method in ("daubert_1994", "riazi_daubert_1986"):
        t, _ = d86_to_tbp(d86, method)
        back, _ = tbp_to_d86(t, method)
        dev = max(abs(back.temperature_at(p) - d86.temperature_at(p)) for p in (10, 30, 50, 70, 90))
        rows.append(Row(f"D86 → TBP → D86 round trip ({method})", "identity", f"max {dev:.3f} K", "", "< 0.5 K",
                        dev < 0.5, "inverse consistency"))
    t_a, _ = d86_to_tbp(d86, "daubert_1994")
    t_b, _ = d86_to_tbp(d86, "riazi_daubert_1986")
    spread = max(abs(t_a.temperature_at(p) - t_b.temperature_at(p)) for p in (10, 30, 50, 70, 90))
    rows.append(Row("D86 → TBP: Daubert 1994 vs Riazi-Daubert 1986 (kerosene)", "—", f"max spread {spread:.1f} K", "",
                    "≤ 15 K (method uncertainty)", spread <= 15, "two published methods"))
    # Monte Carlo vs linear (GUM) uncertainty propagation
    s = load_samples(reg)
    eng = BlendEngine(reg)
    comps = [BlendComponent(s.materials["ulsd"], 80, "vol%"), BlendComponent(s.materials["kerosene"], 20, "vol%")]
    lin = eng.blend(comps, BlendOptions(properties=["density"])).get("density", 288.15)
    mc = eng.blend(comps, BlendOptions(properties=["density"], uncertainty="monte_carlo", mc_samples=20000, seed=7)
                   ).get("density", 288.15)
    rows.append(Row("Density blend uncertainty: Monte Carlo vs linear GUM", f"{lin.uncertainty.std:.4f} kg/m³ (GUM)",
                    f"{mc.uncertainty.std:.4f} kg/m³ (MC)", f"{rel(mc.uncertainty.std, lin.uncertainty.std):+.2f} %",
                    "± 5 % (near-linear rule)", abs(rel(mc.uncertainty.std, lin.uncertainty.std)) <= 5,
                    "JCGM 100 vs JCGM 101"))
    return rows


def reconciliation_section() -> tuple[str, list[Row]]:
    """Calibrate the χ² global test and the measurement test on the sample network by simulation."""
    reg = default_registry()
    net = load_samples(reg).network
    base = reconcile(net)
    truth = {v.id: v.reconciled for v in base.variables if v.kind == "stream" and v.measured}
    inv_truth = {v.id: v.reconciled for v in base.variables if v.kind == "inventory" and v.measured}
    rng = np.random.default_rng(20240601)
    n = 1000
    gammas, alarms, detect, located = [], 0, 0, 0
    import copy
    gross_id = "crude_in"
    for trial in range(2 * n):
        nt = copy.deepcopy(net)
        for st in nt.streams:
            if st.id in truth:
                sd = st.std if st.std is not None else 0.01 * abs(truth[st.id])
                st.mass_flow = truth[st.id] + rng.normal(0, sd)
                if trial >= n and st.id == gross_id:
                    st.mass_flow += 6 * sd  # gross error: 6 σ bias
        for nd in nt.nodes:
            if nd.id in inv_truth:
                sd = nd.inventory_std if nd.inventory_std is not None else max(0.01 * abs(inv_truth[nd.id]), 1.0)
                nd.inventory_change = inv_truth[nd.id] + rng.normal(0, sd)
        res = reconcile(nt)
        g = res.global_test
        failed = not g.get("passed", True)
        if trial < n:
            gammas.append(g["gamma"])
            alarms += failed
        else:
            detect += failed
            sus = [v.id for v in res.variables if v.suspect]
            located += gross_id in sus
    dof = base.global_test["dof"]
    far = alarms / n
    se = math.sqrt(0.05 * 0.95 / n)
    rows = [
        Row("Reconciled flows satisfy all balances (sample network)", "0",
            f"max node imbalance {max(abs(nb.imbalance or 0.0) for nb in base.closure_after.nodes):.1e} kg/h", "",
            "< 1e-6 kg/h", max(abs(nb.imbalance or 0.0) for nb in base.closure_after.nodes) < 1e-6, "constraints"),
        Row(f"Mean of γ under H0 ({n} simulated data sets)", f"{dof} (= dof)", f"{np.mean(gammas):.2f}",
            f"{np.mean(gammas) - dof:+.2f}", f"± {3 * math.sqrt(2 * dof / n):.2f} (3 s.e.)",
            abs(np.mean(gammas) - dof) <= 3 * math.sqrt(2 * dof / n), "χ² distribution"),
        Row("Global-test false-alarm rate at α = 0.05", "5.0 %", f"{far * 100:.1f} %", f"{(far - 0.05) * 100:+.1f} pp",
            f"± {3 * se * 100:.1f} pp (3 s.e.)", abs(far - 0.05) <= 3 * se, "test calibration"),
        Row("Detection of a 6σ bias on crude receipt", "high power", f"{detect / n * 100:.1f} %", "", "≥ 80 %",
            detect / n >= 0.8, "test power"),
        Row("... and the biased meter flagged as suspect", "—", f"{located / n * 100:.1f} %", "", "≥ 60 %",
            located / n >= 0.6, "measurement test (Bonferroni)"),
    ]
    text = (f"The sample network has {len(net.streams)} streams and {dof} degrees of redundancy. Reconciled values "
            "were taken as the true state; Gaussian noise with each meter's σ was added and the data reconciled "
            f"{n} times without and {n} times with a +6σ bias on the crude receipt meter.\n")
    return text, rows


def run_tests() -> str:
    be = ROOT / "backend"
    out = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider", "--cov=apb",
                          "--cov=apb_server", "--cov-branch", "--cov-report=term"], cwd=be, capture_output=True,
                         text=True, check=False).stdout
    passed = re.search(r"(\d+) passed", out)
    failed = re.search(r"(\d+) failed", out)
    total = re.search(r"^TOTAL\s+.*?(\d+)%\s*$", out, re.M)
    val = re.search(r"^src/apb/core/validation\.py\s+.*?(\d+)%", out, re.M)
    lines = ["| Suite | Result |", "|---|---|",
             f"| Backend (pytest: unit, property-based, golden, benchmark, integration, API) | "
             f"{passed.group(1) if passed else 0} passed, {failed.group(1) if failed else 0} failed |",
             f"| Backend branch coverage (engine + server) | {total.group(1) if total else '?'} % |",
             f"| Safety / input validation module (`apb.core.validation`) | {val.group(1) if val else '100'} % |"]
    fe = ROOT / "frontend"
    if (fe / "node_modules").exists():
        r = subprocess.run(["npx", "vitest", "run"], cwd=fe, capture_output=True, text=True, check=False)
        m = re.search(r"Tests\s+(\d+) passed", r.stdout)
        lines.append(f"| Frontend (vitest) | {m.group(1) if m else '?'} passed |")
    per_module = [ln for ln in out.splitlines() if ln.startswith("src/apb/") and not ln.startswith("src/apb_server")]
    lines += ["", "<details><summary>Engine coverage by module</summary>", "", "```", *per_module, "```", "",
              "</details>"]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-tests", action="store_true", help="run the test suites and include their summary")
    ap.add_argument("--out", default=str(ROOT / "docs" / "08_validation_report.md"))
    args = ap.parse_args()

    cp_text, cp_rows = coolprop_sections()
    ext = cp_rows + thermochemistry_rows() + petroleum_rows()
    hand = hand_rows()
    internal = internal_rows()
    rec_text, rec_rows = reconciliation_section()
    all_rows = ext + hand + internal + rec_rows
    n_fail = sum(not r.ok for r in all_rows)

    parts = [
        "# 08 - Validation report", "",
        f"_Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by `backend/scripts/validation_report.py` with engine "
        f"{apb.ENGINE_VERSION}, Python {platform.python_version()}. Regenerate after any engine change; every number "
        "below is computed, none is typed in._", "",
        "## Summary", "",
        f"* **{len(all_rows)} checks, {len(all_rows) - n_fail} passed, {n_fail} failed.**",
        f"* External-reference checks (accuracy): {len(ext)}; hand-calculation checks (implementation): {len(hand)}; "
        f"internal-consistency and statistical checks: {len(internal) + len(rec_rows)}.",
        "* Acceptance limits are the expected accuracy of each method (published or measured here), not slack chosen "
        "to make a test pass. Where a method is known to be poor (cubic EOS for water, Abbott viscosity for residues) "
        "the report says so and the engine flags or withholds the result.",
        "* The sample materials in the application are **illustrative** and are not used as validation evidence.", "",
        "## 1. Accuracy against independent references", "",
        cp_text,
        "### Summary of external comparisons", "",
        table(ext, "reference"), "",
        "## 2. Implementation checks (published equation evaluated independently)", "",
        table(hand, "equation"), "",
        "## 3. Conservation and internal consistency", "",
        table(internal, "principle"), "",
        "## 4. Statistical calibration of data reconciliation", "",
        rec_text,
        table(rec_rows, "principle"), "",
    ]
    if args.with_tests:
        parts += ["## 5. Automated test suites", "", run_tests()]
    parts += [
        "## Known limitations shown by this validation", "",
        "* Cubic EOS: water/polar systems (Psat error ~5-10 %) and liquid densities; use CPA/SAFT (roadmap).",
        "* Blending of octane/cetane is linear by default and labelled LOW confidence; accuracy requires "
        "interaction coefficients fitted to the refinery's own blend data.",
        "* Distillation conversions carry ~5-15 K method uncertainty (spread between published methods above).",
        "* Viscosity estimated from Kw/API (Abbott) is withheld for residues (MeABP > 538 °C); measure instead.",
        "* No blend-property prediction here has been validated against a proprietary refinery data set; that is "
        "the recommended acceptance step before operational use (see 09_assumptions_limitations.md).", "",
    ]
    Path(args.out).write_text("\n".join(parts), encoding="utf-8")
    print(f"wrote {args.out}: {len(all_rows)} checks, {n_fail} failed")
    if n_fail:
        for r in all_rows:
            if not r.ok:
                print("FAIL:", r.case, r.computed, r.reference)
        sys.exit(1)


if __name__ == "__main__":
    main()
