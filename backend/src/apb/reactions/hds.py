"""Lumped hydrotreater (HDS/HDN) model for petroleum streams.

Kinetics (lumped, n-th order in sulfur, isothermal plug flow; standard practice
for hydrotreater performance studies):

    n = 1 :  S_p = S_f exp(-k / LHSV)
    n ≠ 1 :  S_p = [ S_f^(1-n) + (n-1) k / LHSV ]^(1/(1-n))
    k = a · k0 · exp(-Ea/(R T)) · (p_H2 / p_ref)^m          (a = catalyst activity 0-1)

S in wt%, LHSV in 1/h, k in (wt%)^(1-n)/h. HDN uses first-order kinetics
with its own (k0, Ea). All kinetic constants are **user inputs** - they are
catalyst- and feed-specific and must be fitted to plant or pilot data.

Mass balance (closed exactly by construction, assuming no cracking to light
ends): liquid product = feed + H2 chemically consumed - H2S - NH3. Sulfur and
nitrogen balances are verified. Chemical H2 consumption uses stoichiometric
ratios (mol H2 per mol S / N removed, plus optional olefin/aromatic
saturation) that the user can set; defaults are stated as assumptions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from apb.core.errors import Issue, ValidationError, info, warning
from apb.core.units import convert
from apb.core.validation import check_balance

R = 8.314462618
MW_S, MW_N, MW_H2, MW_H2S, MW_NH3 = 32.06, 14.007, 2.016, 34.08, 17.031
NM3_PER_KMOL = 22.414  # m3(n) per kmol, 0 °C, 101.325 kPa


@dataclass
class HDSInput:
    feed_mass_flow: float  # kg/h
    feed_sulfur_wt: float  # wt%
    feed_density: float  # kg/m3 at 15 °C
    lhsv: float  # 1/h
    temperature: float  # K (weighted average bed temperature)
    k0: float  # (wt%)^(1-n)/h
    ea: float  # J/mol
    order: float = 1.0
    activity: float = 1.0  # catalyst activity factor (deactivation), 0-1
    h2_partial_pressure: float | None = None  # bar
    h2_pressure_ref: float = 1.0  # bar
    h2_order: float = 0.0
    feed_nitrogen_wt: float = 0.0
    k0_hdn: float | None = None
    ea_hdn: float | None = None
    h2_per_s: float = 2.0  # mol H2 per mol S removed (C-S hydrogenolysis of sulfides)
    h2_per_n: float = 3.0  # mol H2 per mol N removed
    olefin_saturation_h2: float = 0.0  # kg H2 per kg feed (e.g. from bromine number)
    aromatic_saturation_h2: float = 0.0  # kg H2 per kg feed
    heat_per_mol_h2: float | None = None  # J per mol H2 consumed (exotherm), optional


@dataclass
class HDSResult:
    product_sulfur_wt: float
    product_nitrogen_wt: float
    hds_conversion: float
    hdn_conversion: float
    rate_constant: float
    feed_mass_flow: float
    product_mass_flow: float
    h2s_mass_flow: float
    nh3_mass_flow: float
    h2_consumed_mass_flow: float
    h2_consumption_nm3_per_m3: float
    h2_consumption_scf_per_bbl: float
    heat_release_kw: float | None
    sulfur_balance: dict[str, float]
    nitrogen_balance: dict[str, float]
    mass_balance: dict[str, float]
    assumptions: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["issues"] = [i.to_dict() for i in self.issues]
        return d


def _nth_order(s_f: float, k: float, lhsv: float, n: float) -> float:
    if s_f <= 0:
        return 0.0
    tau = k / lhsv
    if abs(n - 1.0) < 1e-12:
        return s_f * math.exp(-tau)
    base = s_f ** (1.0 - n) + (n - 1.0) * tau
    if base <= 0:  # n < 1: complete conversion within the bed
        return 0.0
    return base ** (1.0 / (1.0 - n))


def hydrotreater(inp: HDSInput) -> HDSResult:
    for name in ("feed_mass_flow", "feed_density", "lhsv", "temperature", "k0"):
        v = getattr(inp, name)
        if not (math.isfinite(v) and v > 0):
            raise ValidationError(f"{name} must be positive")
    if not 0 <= inp.feed_sulfur_wt <= 10 or not 0 <= inp.feed_nitrogen_wt <= 5:
        raise ValidationError("feed sulfur must be 0-10 wt% and nitrogen 0-5 wt%")
    if not 0 < inp.activity <= 1.0:
        raise ValidationError("catalyst activity must be within (0, 1]")
    if inp.order <= 0:
        raise ValidationError("reaction order must be positive")
    issues: list[Issue] = []
    assumptions = [
        "isothermal plug flow at the weighted-average bed temperature",
        f"{inp.h2_per_s:g} mol H2 per mol S removed; {inp.h2_per_n:g} mol H2 per mol N removed",
        "no cracking to light ends; dissolved H2 and solution losses neglected",
        "kinetic constants are user-supplied (catalyst/feed specific)",
    ]
    pfac = 1.0
    if inp.h2_order and inp.h2_partial_pressure:
        pfac = (inp.h2_partial_pressure / inp.h2_pressure_ref) ** inp.h2_order
    k = inp.activity * inp.k0 * math.exp(-inp.ea / (R * inp.temperature)) * pfac
    s_p_target = _nth_order(inp.feed_sulfur_wt, k, inp.lhsv, inp.order)
    n_p_target = inp.feed_nitrogen_wt
    if inp.feed_nitrogen_wt > 0:
        if inp.k0_hdn is not None and inp.ea_hdn is not None:
            kn = inp.activity * inp.k0_hdn * math.exp(-inp.ea_hdn / (R * inp.temperature))
            n_p_target = inp.feed_nitrogen_wt * math.exp(-kn / inp.lhsv)
        else:
            issues.append(info("HDS.NO_HDN", "no HDN kinetics given: nitrogen assumed unconverted"))

    m_f = inp.feed_mass_flow
    extra_h2 = (inp.olefin_saturation_h2 + inp.aromatic_saturation_h2) * m_f  # kg/h

    # Unknowns: S removed (kg/h) x, N removed (kg/h) y; product mass m_p = m_f + H2 - H2S - NH3.
    # Product concentrations are on the product mass basis: m_f s_f - x = m_p s_p (same for N).
    a_s = inp.h2_per_s * MW_H2 / MW_S - MW_H2S / MW_S  # d(m_p)/dx
    a_n = inp.h2_per_n * MW_H2 / MW_N - MW_NH3 / MW_N  # d(m_p)/dy
    s_f, n_f = inp.feed_sulfur_wt / 100.0, inp.feed_nitrogen_wt / 100.0
    s_p, n_p = s_p_target / 100.0, n_p_target / 100.0
    # linear system:  x + s_p(m_f + extra + a_s x + a_n y) = m_f s_f ;  y + n_p(...) = m_f n_f
    a11, a12, b1 = 1.0 + s_p * a_s, s_p * a_n, m_f * s_f - s_p * (m_f + extra_h2)
    a21, a22, b2 = n_p * a_s, 1.0 + n_p * a_n, m_f * n_f - n_p * (m_f + extra_h2)
    det = a11 * a22 - a12 * a21
    x = (b1 * a22 - a12 * b2) / det
    y = (a11 * b2 - a21 * b1) / det
    h2s = x * MW_H2S / MW_S
    nh3 = y * MW_NH3 / MW_N
    h2 = x / MW_S * inp.h2_per_s * MW_H2 + y / MW_N * inp.h2_per_n * MW_H2 + extra_h2
    m_p = m_f + h2 - h2s - nh3
    s_out = m_p * s_p
    n_out = m_p * n_p
    issues += check_balance("sulfur", m_f * s_f, s_out + h2s * MW_S / MW_H2S, rel_tol=1e-9)
    issues += check_balance("nitrogen", m_f * n_f, n_out + nh3 * MW_N / MW_NH3, rel_tol=1e-9, abs_tol=1e-9)
    issues += check_balance("mass", m_f + h2, m_p + h2s + nh3, rel_tol=1e-12)
    feed_vol = m_f / inp.feed_density  # m3/h
    h2_nm3 = h2 / MW_H2 * NM3_PER_KMOL
    nm3_per_m3 = h2_nm3 / feed_vol
    scf_per_bbl = nm3_per_m3 * convert(1.0, "Nm3", "SCF") / convert(1.0, "m3", "bbl") * 1.0
    heat = None
    if inp.heat_per_mol_h2 is not None:
        heat = h2 / MW_H2 * 1000.0 * inp.heat_per_mol_h2 / 3.6e6  # kW
    if s_p_target < 0.001 and inp.feed_sulfur_wt > 0:
        issues.append(info("HDS.ULTRA_LOW", f"product sulfur {s_p_target * 1e4:.1f} mg/kg (ultra-low sulfur regime); "
                                            "lumped kinetics are least reliable here (refractory species)"))
    if inp.temperature > 693.15:
        issues.append(warning("HDS.HIGH_T", "bed temperature above 420 °C: cracking and coking, not modelled"))
    return HDSResult(
        product_sulfur_wt=s_p_target, product_nitrogen_wt=n_p_target,
        hds_conversion=1.0 - (s_out / (m_f * s_f)) if s_f > 0 else 0.0,
        hdn_conversion=1.0 - (n_out / (m_f * n_f)) if n_f > 0 else 0.0,
        rate_constant=k, feed_mass_flow=m_f, product_mass_flow=m_p, h2s_mass_flow=h2s, nh3_mass_flow=nh3,
        h2_consumed_mass_flow=h2, h2_consumption_nm3_per_m3=nm3_per_m3, h2_consumption_scf_per_bbl=scf_per_bbl,
        heat_release_kw=heat,
        sulfur_balance={"in": m_f * s_f, "product": s_out, "h2s": h2s * MW_S / MW_H2S},
        nitrogen_balance={"in": m_f * n_f, "product": n_out, "nh3": nh3 * MW_N / MW_NH3},
        mass_balance={"in": m_f + h2, "out": m_p + h2s + nh3},
        assumptions=assumptions, issues=issues)
