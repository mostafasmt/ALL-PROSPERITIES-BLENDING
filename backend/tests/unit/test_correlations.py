"""Petroleum correlations checked against independent reference values."""

from __future__ import annotations

import math

import pytest

from apb.core.errors import ValidationError
from apb.correlations import petroleum as pc

# n-heptane reference data (Poling, Prausnitz & O'Connell 2001): Tb 371.58 K, SG 0.6882,
# MW 100.204, Tc 540.2 K, Pc 27.4 bar, omega 0.350, nD20 1.3876
HEPTANE = {"tb": 371.58, "sg": 0.6882, "mw": 100.204, "tc": 540.2, "pc": 27.4e5, "omega": 0.350, "n": 1.3876}


def test_api_sg_definitions() -> None:
    assert pc.api_from_sg(1.0) == pytest.approx(10.0)
    assert pc.sg_from_api(10.0) == pytest.approx(1.0)
    assert pc.sg_from_api(pc.api_from_sg(0.8123)) == pytest.approx(0.8123)
    assert pc.density60_from_sg(1.0) == pytest.approx(999.016)
    assert pc.sg_from_density60(999.016) == pytest.approx(1.0)
    with pytest.raises(ValidationError):
        pc.sg_from_api(-140.0)
    with pytest.raises(ValidationError):
        pc.api_from_sg(0.0)


def test_watson_k() -> None:
    kw = pc.watson_k(HEPTANE["tb"], HEPTANE["sg"])
    assert kw == pytest.approx(12.72, abs=0.02)  # n-paraffins have Kw ~ 12.7
    assert pc.sg_from_watson_k(HEPTANE["tb"], kw) == pytest.approx(HEPTANE["sg"])


def test_riazi_daubert_mw_against_heptane() -> None:
    assert pc.mw_riazi_daubert_1987(HEPTANE["tb"], HEPTANE["sg"]) == pytest.approx(HEPTANE["mw"], rel=0.005)
    assert pc.mw_riazi_daubert_1980(HEPTANE["tb"], HEPTANE["sg"]) == pytest.approx(HEPTANE["mw"], rel=0.08)
    ok = pc.mw_result(HEPTANE["tb"], HEPTANE["sg"])
    assert ok.in_range and not ok.issues
    out = pc.mw_result(250.0, 0.6)
    assert not out.in_range and out.issues[0].code == "CORRELATION.EXTRAPOLATED"


def test_kesler_lee_critical_and_acentric() -> None:
    tc, pcrit = pc.critical_kesler_lee(HEPTANE["tb"], HEPTANE["sg"])
    assert tc == pytest.approx(HEPTANE["tc"], rel=0.005)
    assert pcrit == pytest.approx(HEPTANE["pc"], rel=0.05)
    w = pc.acentric_kesler_lee(HEPTANE["tb"], HEPTANE["tc"], HEPTANE["pc"])
    assert w == pytest.approx(HEPTANE["omega"], abs=0.005)
    # heavy region (Tb/Tc >= 0.8) needs Kw
    with pytest.raises(ValidationError):
        pc.acentric_kesler_lee(800.0, 950.0, 1.2e6)
    assert 0.5 < pc.acentric_kesler_lee(800.0, 950.0, 1.2e6, kw=11.8) < 2.0


def test_refractive_index() -> None:
    assert pc.refractive_index_riazi_daubert(HEPTANE["tb"], HEPTANE["sg"]) == pytest.approx(HEPTANE["n"], rel=0.015)


def test_flash_point_and_domain() -> None:
    fp = pc.flash_point_riazi(450.0)
    assert 320.0 < fp < 335.0  # kerosene-range fraction: ~50-60 °C
    with pytest.raises(ValidationError):
        pc.flash_point_riazi(-1.0)


def test_cetane_index_methods_agree_for_diesel() -> None:
    cci = pc.cetane_index_d4737a(840.0, 220.0, 280.0, 340.0)
    ci = pc.cetane_index_d976(840.0, 280.0)
    assert cci == pytest.approx(ci, abs=1.5)  # two independent ASTM correlations
    assert pc.cetane_index_result(840.0, 220.0, 280.0, 340.0).in_range
    out = pc.cetane_index_result(700.0, 60.0, 100.0, 150.0)
    assert not out.in_range and out.confidence.name == "LOW"


def test_heating_values_consistent_with_formation_data() -> None:
    # methane: C 74.87 wt%, H 25.13 wt%; ΔHf-based HHV 55.51 MJ/kg and LHV 50.03 MJ/kg (component DB)
    from apb.thermo.components import default_db
    ch4 = default_db().get("methane")
    hhv = pc.hhv_channiwala_parikh(74.87, 25.13)
    assert hhv == pytest.approx(ch4.hhv, rel=0.01)  # correlation within its reported 1.45 % AAE
    assert pc.lhv_from_hhv(ch4.hhv, 25.13) == pytest.approx(ch4.lhv, rel=0.001)  # exact latent-heat bookkeeping
    assert pc.hhv_cragoe(0.876) == pytest.approx(45.2, abs=0.3)
    with pytest.raises(ValidationError):
        pc.hhv_channiwala_parikh(120, 0)
    with pytest.raises(ValidationError):
        pc.lhv_from_hhv(45, 120)


def test_d341_walther() -> None:
    for nu in (0.5, 1.0, 2.0, 10.0, 1000.0):
        # the D341 closed-form inverse is itself an approximation (~1e-4 relative at 0.5 cSt)
        assert pc.walther_nu(pc.walther_z(nu)) == pytest.approx(nu, rel=2e-4)
    a, b = pc.walther_fit([(313.15, 30.0), (373.15, 5.0)])
    assert pc.walther_viscosity(a, b, 313.15) == pytest.approx(30.0, rel=1e-6)
    assert pc.walther_viscosity(a, b, 373.15) == pytest.approx(5.0, rel=1e-6)
    inside = pc.viscosity_at_temperature([(313.15, 30.0), (373.15, 5.0)], 323.15)
    assert 5.0 < inside.value < 30.0 and inside.in_range
    outside = pc.viscosity_at_temperature([(313.15, 30.0), (373.15, 5.0)], 293.15)
    assert outside.value > 30.0 and not outside.in_range and outside.issues
    with pytest.raises(ValidationError):
        pc.walther_fit([(313.15, 30.0)])
    with pytest.raises(ValidationError):
        pc.walther_nu(0.5)


def test_abbott_viscosity_plausible() -> None:
    v100, v210 = pc.viscosity_abbott(11.8, 30.0)
    assert 5.0 < v100 < 15.0 and 1.5 < v210 < 4.0 and v100 > v210


def test_volume_correction() -> None:
    t60 = (60 + 459.67) / 1.8
    assert pc.vcf(850.0, t60) == pytest.approx(1.0)
    assert pc.vcf(850.0, t60 + 20.0) < 1.0  # hotter -> less dense
    assert pc.density_at(850.0, 288.15, 288.15) == pytest.approx(850.0, rel=1e-9)
    back = pc.density_at(pc.density_at(850.0, 288.15, 323.15), 323.15, 288.15)
    assert back == pytest.approx(850.0, rel=1e-8)
    for cls in ("gasoline", "jet", "fuel_oil", "lube", "transition", "refined"):
        assert 0.95 < pc.vcf(800.0, 320.0, cls) < 1.0
    assert pc.refined_class(700) == "gasoline" and pc.refined_class(780) == "transition"
    assert pc.refined_class(800) == "jet" and pc.refined_class(900) == "fuel_oil"
    with pytest.raises(ValidationError):
        pc.vcf(850.0, 300.0, "unknown")


def test_shrinkage_api_12_3() -> None:
    # 1000 bbl natural gasoline (86.5 API) into 5000 bbl crude (30.7 API): C = 16.67 vol%, G = 55.8
    assert pc.shrinkage_api_12_3(100 / 6, 86.5, 30.7) == pytest.approx(0.291, abs=0.002)
    assert pc.shrinkage_api_12_3(0.0, 60, 30) == 0.0
    with pytest.raises(ValidationError):
        pc.shrinkage_api_12_3(10, 20, 30)
    with pytest.raises(ValidationError):
        pc.shrinkage_api_12_3(120, 60, 30)


def test_positive_input_guard() -> None:
    with pytest.raises(ValidationError):
        pc.watson_k(math.nan, 0.8)
