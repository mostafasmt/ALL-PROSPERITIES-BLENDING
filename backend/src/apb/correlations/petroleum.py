"""Petroleum-fraction characterization correlations.

Each function documents: reference, units, validity range and known
limitations. Functions return plain floats for composability; the
``*_result`` helpers wrap them into :class:`CorrelationResult` with quality,
confidence, uncertainty and validity diagnostics.

References
----------
[RD80]  Riazi, M.R., Daubert, T.E. (1980) Hydrocarbon Processing 59(3), 115-116.
[RD87]  Riazi, M.R., Daubert, T.E. (1987) Ind. Eng. Chem. Res. 26, 755-759 (API TDB 2B2.1).
[KL76]  Kesler, M.G., Lee, B.I. (1976) Hydrocarbon Processing 55(3), 153-158.
[LK75]  Lee, B.I., Kesler, M.G. (1975) AIChE J. 21, 510-527.
[Riazi] Riazi, M.R. (2005) Characterization and Properties of Petroleum Fractions, ASTM MNL50.
[D341]  ASTM D341 - Viscosity-temperature charts (Walther equation, 2009+ form).
[D4737] ASTM D4737 - Calculated cetane index by four-variable equation (Procedure A).
[D976]  ASTM D976 - Calculated cetane index of distillate fuels (two-variable).
[CP02]  Channiwala, S.A., Parikh, P.P. (2002) Fuel 81, 1051-1063.
[NBS]   Cragoe, C.S. (1929) Thermal properties of petroleum products, NBS Misc. Publ. 97.
[D1250] ASTM D1250-80 / API MPMS Ch. 11.1 (1980) volume correction factors (generalized products).
[12.3]  API MPMS Ch. 12.3 - Volumetric shrinkage resulting from blending light hydrocarbons with crude oil.
[Ab71]  Abbott, M.M., Kaufmann, T.G., Domash, L. (1971) Can. J. Chem. Eng. 49, 379-384 (as given in [Riazi]).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from apb.core.errors import Issue, ValidationError, warning
from apb.core.provenance import Confidence, DataQuality, Uncertainty

WATER_DENSITY_60F = 999.016  # kg/m3 (IAPWS-95 at 15.556 °C, 101.325 kPa)
BTU_PER_LB_TO_MJ_PER_KG = 2.326e-3  # exact (IT Btu/lb = 2326 J/kg)
HFG_WATER_25C = 2.4417  # MJ/kg, latent heat of water at 25 °C (IAPWS)
MW_H2O_PER_H2 = 18.015 / 2.016  # kg water formed per kg hydrogen


@dataclass(frozen=True)
class CorrelationResult:
    value: float
    method: str
    reference: str
    quality: DataQuality = DataQuality.CORRELATED
    confidence: Confidence = Confidence.MEDIUM
    uncertainty: Uncertainty | None = None
    issues: tuple[Issue, ...] = field(default_factory=tuple)
    in_range: bool = True


def _require_positive(**kw: float) -> None:
    for k, v in kw.items():
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise ValidationError(f"{k} must be a positive finite number, got {v!r}", parameter=k)


# ------------------------------------------------------------------------------------ gravity
def api_from_sg(sg: float) -> float:
    """API gravity from specific gravity 60/60 °F (definition, exact)."""
    _require_positive(sg=sg)
    return 141.5 / sg - 131.5


def sg_from_api(api: float) -> float:
    """Specific gravity 60/60 °F from API gravity (definition, exact)."""
    if not math.isfinite(api) or api <= -131.5:
        raise ValidationError(f"API gravity must be > -131.5, got {api}")
    return 141.5 / (api + 131.5)


def density60_from_sg(sg: float) -> float:
    """Density at 60 °F [kg/m3] from SG 60/60 °F."""
    _require_positive(sg=sg)
    return sg * WATER_DENSITY_60F


def sg_from_density60(rho60: float) -> float:
    _require_positive(rho60=rho60)
    return rho60 / WATER_DENSITY_60F


# ------------------------------------------------------------------------------------ Watson K
def watson_k(tb_k: float, sg: float) -> float:
    """Watson (UOP) characterization factor Kw = Tb[°R]^(1/3) / SG.

    ``tb_k`` should be the mean average boiling point (MeABP) for mixtures.
    """
    _require_positive(tb_k=tb_k, sg=sg)
    return (tb_k * 1.8) ** (1.0 / 3.0) / sg


def sg_from_watson_k(tb_k: float, kw: float) -> float:
    _require_positive(tb_k=tb_k, kw=kw)
    return (tb_k * 1.8) ** (1.0 / 3.0) / kw


# ------------------------------------------------------------------------------------ molecular weight
def mw_riazi_daubert_1987(tb_k: float, sg: float) -> float:
    """Molecular weight [g/mol] from Tb [K] and SG, Riazi-Daubert (1987) / API TDB 2B2.1.

    M = 42.965 exp(2.097e-4 Tb - 7.78712 SG + 2.08476e-3 Tb SG) Tb^1.26007 SG^4.98308
    Recommended range: M 70-700 (Tb ~ 300-850 K). Reported average error ~3.5 % [Riazi].
    """
    _require_positive(tb_k=tb_k, sg=sg)
    return 42.965 * math.exp(2.097e-4 * tb_k - 7.78712 * sg + 2.08476e-3 * tb_k * sg) * tb_k**1.26007 * sg**4.98308


def mw_riazi_daubert_1980(tb_k: float, sg: float) -> float:
    """Simplified Riazi-Daubert (1980): M = 1.6607e-4 Tb^2.1962 SG^-1.0164 (Tb in K). Range M 70-300."""
    _require_positive(tb_k=tb_k, sg=sg)
    return 1.6607e-4 * tb_k**2.1962 * sg**-1.0164


def mw_result(tb_k: float, sg: float) -> CorrelationResult:
    mw = mw_riazi_daubert_1987(tb_k, sg)
    issues: list[Issue] = []
    in_range = 300.0 <= tb_k <= 850.0
    if not in_range:
        issues.append(warning("CORRELATION.EXTRAPOLATED",
                              f"Riazi-Daubert (1987) MW applied at Tb = {tb_k:.0f} K outside its 300-850 K range",
                              correlation="mw_riazi_daubert_1987"))
    return CorrelationResult(mw, "mw_riazi_daubert_1987", "Riazi & Daubert (1987), API TDB 2B2.1",
                             confidence=Confidence.MEDIUM if in_range else Confidence.LOW,
                             uncertainty=Uncertainty(std=mw * (0.035 if in_range else 0.10),
                                                     basis="reported average deviation ~3.5 % (Riazi 2005); "
                                                           "tripled outside range"),
                             issues=tuple(issues), in_range=in_range)


# ------------------------------------------------------------------------------------ critical properties
def critical_kesler_lee(tb_k: float, sg: float) -> tuple[float, float]:
    """Critical temperature [K] and pressure [Pa], Kesler-Lee (1976).

    Tc[°R] = 341.7 + 811 SG + (0.4244 + 0.1174 SG) Tb + (0.4669 - 3.2623 SG) 1e5 / Tb
    ln Pc[psia] = 8.3634 - 0.0566/SG - (0.24244 + 2.2898/SG + 0.11857/SG²) 1e-3 Tb
                  + (1.4685 + 3.648/SG + 0.47227/SG²) 1e-7 Tb² - (0.42019 + 1.6977/SG²) 1e-10 Tb³
    with Tb in °R.
    """
    _require_positive(tb_k=tb_k, sg=sg)
    tb = tb_k * 1.8
    tc_r = 341.7 + 811.0 * sg + (0.4244 + 0.1174 * sg) * tb + (0.4669 - 3.2623 * sg) * 1e5 / tb
    ln_pc = (8.3634 - 0.0566 / sg - (0.24244 + 2.2898 / sg + 0.11857 / sg**2) * 1e-3 * tb
             + (1.4685 + 3.648 / sg + 0.47227 / sg**2) * 1e-7 * tb**2
             - (0.42019 + 1.6977 / sg**2) * 1e-10 * tb**3)
    return tc_r / 1.8, math.exp(ln_pc) * 6894.757293168361


def acentric_kesler_lee(tb_k: float, tc_k: float, pc_pa: float, kw: float | None = None) -> float:
    """Acentric factor, Lee-Kesler (1975) for Tbr < 0.8; Kesler-Lee (1976) Kw form for Tbr >= 0.8."""
    _require_positive(tb_k=tb_k, tc_k=tc_k, pc_pa=pc_pa)
    tbr = tb_k / tc_k
    if tbr < 0.8:
        pc_atm = pc_pa / 101325.0
        num = -math.log(pc_atm) - 5.92714 + 6.09648 / tbr + 1.28862 * math.log(tbr) - 0.169347 * tbr**6
        den = 15.2518 - 15.6875 / tbr - 13.4721 * math.log(tbr) + 0.43577 * tbr**6
        return num / den
    if kw is None:
        raise ValidationError("Watson K is required for the Kesler-Lee acentric factor when Tb/Tc >= 0.8")
    return -7.904 + 0.1352 * kw - 0.007465 * kw**2 + 8.359 * tbr + (1.408 - 0.01063 * kw) / tbr


# ------------------------------------------------------------------------------------ refractive index
def refractive_index_riazi_daubert(tb_k: float, sg: float) -> float:
    """Refractive index nD20 via I = (n²-1)/(n²+2), Riazi-Daubert (1980/1987). Range M 70-300.

    I = 2.266e-2 exp(3.905e-4 Tb + 2.468 SG - 5.704e-4 Tb SG) Tb^0.0572 SG^-0.720  (Tb in K)
    """
    _require_positive(tb_k=tb_k, sg=sg)
    i = 2.266e-2 * math.exp(3.905e-4 * tb_k + 2.468 * sg - 5.704e-4 * tb_k * sg) * tb_k**0.0572 * sg**-0.720
    return math.sqrt((1.0 + 2.0 * i) / (1.0 - i))


# ------------------------------------------------------------------------------------ flash point
def flash_point_riazi(t10_d86_k: float) -> float:
    """Flash point [K] from ASTM D86 10 % temperature [K] (Riazi 2005, API method).

    1/TF = -0.024209 + 2.84947/T10 + 3.4254e-3 ln(T10)
    Estimates a closed-cup flash point; typical deviations are several K.
    """
    _require_positive(t10_d86_k=t10_d86_k)
    inv = -0.024209 + 2.84947 / t10_d86_k + 3.4254e-3 * math.log(t10_d86_k)
    if inv <= 0:
        raise ValidationError("flash point correlation outside its domain")
    return 1.0 / inv


# ------------------------------------------------------------------------------------ cetane index
def cetane_index_d4737a(density15_kg_m3: float, t10_c: float, t50_c: float, t90_c: float) -> float:
    """ASTM D4737 Procedure A four-variable calculated cetane index.

    CCI = 45.2 + 0.0892 T10N + (0.131 + 0.901 B) T50N + (0.0523 - 0.420 B) T90N
          + 0.00049 (T10N² - T90N²) + 107 B + 60 B²
    D = density at 15 °C [g/mL]; DN = D - 0.85; B = exp(-3.5 DN) - 1;
    T10N = T10 - 215; T50N = T50 - 260; T90N = T90 - 310 (D86, °C).
    """
    _require_positive(density15_kg_m3=density15_kg_m3)
    d = density15_kg_m3 / 1000.0
    b = math.exp(-3.5 * (d - 0.85)) - 1.0
    t10n, t50n, t90n = t10_c - 215.0, t50_c - 260.0, t90_c - 310.0
    return (45.2 + 0.0892 * t10n + (0.131 + 0.901 * b) * t50n + (0.0523 - 0.420 * b) * t90n
            + 0.00049 * (t10n**2 - t90n**2) + 107.0 * b + 60.0 * b**2)


def cetane_index_d976(density15_kg_m3: float, t50_c: float) -> float:
    """ASTM D976 two-variable cetane index: CI = 454.74 - 1641.416 D + 774.74 D² - 0.554 B + 97.803 (log B)²."""
    _require_positive(density15_kg_m3=density15_kg_m3, t50_c=t50_c)
    d = density15_kg_m3 / 1000.0
    return 454.74 - 1641.416 * d + 774.74 * d**2 - 0.554 * t50_c + 97.803 * math.log10(t50_c) ** 2


def cetane_index_result(density15: float, t10_c: float, t50_c: float, t90_c: float) -> CorrelationResult:
    cci = cetane_index_d4737a(density15, t10_c, t50_c, t90_c)
    issues: list[Issue] = []
    in_range = 780.0 <= density15 <= 900.0 and 180.0 <= t50_c <= 360.0
    if not in_range:
        issues.append(warning("CORRELATION.OUT_OF_SCOPE",
                              "ASTM D4737 is intended for middle distillates; inputs are outside the typical "
                              "diesel range (density 780-900 kg/m3, T50 180-360 °C)", correlation="d4737"))
    return CorrelationResult(cci, "cetane_index_d4737a", "ASTM D4737 Procedure A",
                             confidence=Confidence.MEDIUM if in_range else Confidence.LOW,
                             uncertainty=Uncertainty(std=2.0, basis="engineering-judgement default; CCI is a "
                                                                    "correlation for cetane number"),
                             issues=tuple(issues), in_range=in_range)


# ------------------------------------------------------------------------------------ heating value
def hhv_cragoe(sg: float) -> float:
    """Gross heating value [MJ/kg] of petroleum oils from SG: HHV[Btu/lb] = 22320 - 3780 SG² [NBS]."""
    _require_positive(sg=sg)
    return (22320.0 - 3780.0 * sg**2) * BTU_PER_LB_TO_MJ_PER_KG


def hhv_channiwala_parikh(c: float, h: float, s: float = 0.0, o: float = 0.0, n: float = 0.0,
                          ash: float = 0.0) -> float:
    """HHV [MJ/kg] from elemental analysis in wt% (dry basis) [CP02].

    HHV = 0.3491 C + 1.1783 H + 0.1005 S - 0.1034 O - 0.0151 N - 0.0211 Ash
    Reported average absolute error 1.45 % over solid, liquid and gaseous fuels.
    """
    for k, v in dict(c=c, h=h, s=s, o=o, n=n, ash=ash).items():
        if not math.isfinite(v) or v < 0 or v > 100:
            raise ValidationError(f"{k} must be in [0, 100] wt%, got {v}")
    return 0.3491 * c + 1.1783 * h + 0.1005 * s - 0.1034 * o - 0.0151 * n - 0.0211 * ash


def lhv_from_hhv(hhv_mj_kg: float, hydrogen_wt: float, water_wt: float = 0.0) -> float:
    """LHV = HHV - h_fg(25 °C) x (water formed from H + free water) per kg fuel."""
    if not (0 <= hydrogen_wt <= 100 and 0 <= water_wt <= 100):
        raise ValidationError("hydrogen and water contents must be in [0, 100] wt%")
    return hhv_mj_kg - HFG_WATER_25C * (MW_H2O_PER_H2 * hydrogen_wt / 100.0 + water_wt / 100.0)


# ------------------------------------------------------------------------------------ viscosity (ASTM D341)
def walther_z(nu_cst: float) -> float:
    """ASTM D341 Z parameter: Z = ν + 0.7 + exp(-1.47 - 1.84ν - 0.51ν²)."""
    _require_positive(nu_cst=nu_cst)
    return nu_cst + 0.7 + math.exp(-1.47 - 1.84 * nu_cst - 0.51 * nu_cst**2)


def walther_nu(z: float) -> float:
    """Inverse of :func:`walther_z` (ASTM D341 closed-form approximation)."""
    if z <= 0.7:
        raise ValidationError("Walther Z must exceed 0.7")
    x = z - 0.7
    return x - math.exp(-0.7487 - 3.295 * x + 0.6119 * x**2 - 0.3193 * x**3)


def walther_fit(points: list[tuple[float, float]]) -> tuple[float, float]:
    """Fit log10(log10(Z)) = A - B log10(T[K]) to (T[K], ν[cSt]) points (least squares).

    Needs at least two points at distinct temperatures.
    """
    pts = sorted(points)
    if len(pts) < 2 or pts[0][0] == pts[-1][0]:
        raise ValidationError("at least two viscosities at different temperatures are required (ASTM D341)")
    xs = [math.log10(t) for t, _ in pts]
    ys = [math.log10(math.log10(walther_z(nu))) for _, nu in pts]
    n = len(xs)
    xm, ym = sum(xs) / n, sum(ys) / n
    sxx = sum((x - xm) ** 2 for x in xs)
    slope = sum((x - xm) * (y - ym) for x, y in zip(xs, ys, strict=True)) / sxx
    a = ym - slope * xm
    return a, -slope


def walther_viscosity(a: float, b: float, t_k: float) -> float:
    """Kinematic viscosity [cSt] at T [K] from D341 constants."""
    _require_positive(t_k=t_k)
    z = 10.0 ** (10.0 ** (a - b * math.log10(t_k)))
    return walther_nu(z)


def viscosity_at_temperature(points: list[tuple[float, float]], t_k: float) -> CorrelationResult:
    """Interpolate/extrapolate kinematic viscosity with ASTM D341 from >= 2 measurements."""
    a, b = walther_fit(points)
    nu = walther_viscosity(a, b, t_k)
    temps = [p[0] for p in points]
    inside = min(temps) - 1e-9 <= t_k <= max(temps) + 1e-9
    issues: tuple[Issue, ...] = ()
    if not inside:
        issues = (warning("CORRELATION.EXTRAPOLATED",
                          f"ASTM D341 extrapolation to {t_k - 273.15:.1f} °C outside measured range "
                          f"{min(temps) - 273.15:.1f}-{max(temps) - 273.15:.1f} °C"),)
    return CorrelationResult(nu, "astm_d341_walther", "ASTM D341 (Walther equation)",
                             quality=DataQuality.CORRELATED,
                             confidence=Confidence.HIGH if inside else Confidence.MEDIUM,
                             uncertainty=Uncertainty(std=nu * (0.01 if inside else 0.05),
                                                     basis="engineering-judgement default for D341 "
                                                           "interpolation/extrapolation"),
                             issues=issues, in_range=inside)


def viscosity_abbott(kw: float, api: float) -> tuple[float, float]:
    """Kinematic viscosity [cSt] at 100 °F and 210 °F from Kw and API [Ab71]; low accuracy (~15-20 %+).

    Use only when no measured viscosity exists. Range: 0 < API < 80, 10 < Kw < 13.
    """
    log_nu100 = (4.39371 - 1.94733 * kw + 0.12769 * kw**2 + 3.2629e-4 * api**2 - 1.18246e-2 * kw * api
                 + (0.171617 * kw**2 + 10.9943 * api + 9.50663e-2 * api**2 - 0.860218 * kw * api)
                 / (api + 50.3642 - 4.78231 * kw))
    log_nu210 = (-0.463634 - 0.166532 * api + 5.13447e-4 * api**2 - 8.48995e-3 * kw * api
                 + (8.0325e-2 * kw + 1.24899 * api + 0.19768 * api**2) / (api + 26.786 - 2.6296 * kw))
    return 10.0**log_nu100, 10.0**log_nu210


# ------------------------------------------------------------------------------------ thermal expansion
_VCF_CLASSES = {
    "crude": (341.0957, 0.0),
    "gasoline": (192.4571, 0.2438),
    "jet": (330.3010, 0.0),
    "fuel_oil": (103.8720, 0.2701),
    "lube": (0.0, 0.34878),
}


def _alpha60(rho60: float, product_class: str) -> float:
    if product_class == "transition":
        return -0.00186840 + 1489.0670 / rho60**2
    if product_class == "refined":
        product_class = refined_class(rho60)
        return _alpha60(rho60, product_class)
    try:
        k0, k1 = _VCF_CLASSES[product_class]
    except KeyError:
        raise ValidationError(f"unknown product class '{product_class}' for volume correction") from None
    return (k0 + k1 * rho60) / rho60**2


def refined_class(rho60: float) -> str:
    """Generalized refined-product class by density at 60 °F (ASTM D1250-80 Table 6B/24B ranges)."""
    if rho60 < 770.5:
        return "gasoline"
    if rho60 < 787.5:
        return "transition"
    if rho60 < 838.5:
        return "jet"
    return "fuel_oil"


def vcf(rho60: float, t_k: float, product_class: str = "crude") -> float:
    """Correction for temperature of liquid, CTL = V60/V_T = ρ_T/ρ60 (ASTM D1250-80 / API MPMS 11.1, 1980 form).

    VCF = exp(-α60 ΔT (1 + 0.8 α60 ΔT)), ΔT = T[°F] - 60, α60 = (K0 + K1 ρ60)/ρ60².
    Suitable for engineering density referencing; custody transfer must use a certified
    implementation of the current API MPMS 11.1 (2004+).
    """
    _require_positive(rho60=rho60, t_k=t_k)
    a = _alpha60(rho60, product_class)
    dt = t_k * 1.8 - 459.67 - 60.0
    return math.exp(-a * dt * (1.0 + 0.8 * a * dt))


def density_at(rho_ref: float, t_ref_k: float, t_k: float, product_class: str = "crude") -> float:
    """Convert density measured at ``t_ref_k`` to ``t_k`` via the 60 °F base density (fixed point)."""
    _require_positive(rho_ref=rho_ref, t_ref_k=t_ref_k, t_k=t_k)
    rho60 = rho_ref
    for _ in range(50):
        new = rho_ref / vcf(rho60, t_ref_k, product_class)
        if abs(new - rho60) < 1e-9:
            rho60 = new
            break
        rho60 = new
    return rho60 * vcf(rho60, t_k, product_class)


# ------------------------------------------------------------------------------------ shrinkage
def shrinkage_api_12_3(light_vol_pct: float, api_light: float, api_heavy: float) -> float:
    """Volumetric shrinkage [% of ideal total volume] of a light-hydrocarbon + crude blend (API MPMS 12.3).

    S = 4.86e-8 C (100 - C)^0.819 G^2.28, C = vol% of light component, G = API difference.
    """
    if not 0 <= light_vol_pct <= 100:
        raise ValidationError("light component concentration must be within 0-100 vol%")
    g = api_light - api_heavy
    if g < 0:
        raise ValidationError("the 'light' component must have the higher API gravity")
    return 4.86e-8 * light_vol_pct * (100.0 - light_vol_pct) ** 0.819 * g**2.28
