"""Distillation curves: validation, interpolation, extrapolation, conversions, blending."""

from __future__ import annotations

import math

import numpy as np
import pytest

from apb.core.errors import InsufficientDataError, ValidationError
from apb.core.provenance import DataQuality
from apb.distillation.blending import blend_curves, blend_tbp_curves
from apb.distillation.conversions import (
    METHODS,
    aet_from_subatmospheric,
    d86_to_tbp,
    d1160_to_aet,
    subatmospheric_from_aet,
    tbp_to_d86,
    to_tbp,
)
from apb.distillation.curves import CurveBasis, CurveType, DistillationCurve, RiaziFit, fit_riazi

K = 273.15
KERO_D86 = [(0, 165.6), (10, 176.7), (30, 193.3), (50, 206.7), (70, 222.8), (90, 242.8), (100, 260.0)]
CRUDE_TBP = [(5, 70), (10, 105), (20, 160), (30, 215), (40, 265), (50, 320), (60, 380), (70, 450), (80, 530)]


def d86(points=KERO_D86) -> DistillationCurve:
    return DistillationCurve.from_points("D86", points)


class TestCurveModel:
    def test_from_points_units_and_basis(self) -> None:
        c = DistillationCurve.from_points("D86", [(10, 400), (50, 450), (90, 500)], unit="degF")
        assert c.basis == CurveBasis.VOLUME
        assert c.temperatures[0] == pytest.approx((400 + 459.67) / 1.8)
        s = DistillationCurve.from_points("D2887", [(10, 200), (90, 400)])
        assert s.basis == CurveBasis.MASS

    @pytest.mark.parametrize("points,msg", [
        ([(10, 200), (50, 190)], "increase"),
        ([(10, 200)], "two points"),
        ([(10, 200), (110, 300)], "0-100"),
        ([(10, 200), (10, 300)], "duplicate"),
        ([(10, -300), (50, 300)], "non-physical"),
    ])
    def test_invalid_curves(self, points, msg) -> None:
        with pytest.raises(ValidationError) as e:
            DistillationCurve.from_points("TBP", points)
        assert msg in str(e.value)

    def test_validate_length_mismatch_and_warnings(self) -> None:
        c = DistillationCurve(CurveType.TBP, CurveBasis.VOLUME, (1.0, 2.0), (300.0,))
        assert c.validate()[0].code == "DISTILLATION.LENGTH"
        hot = DistillationCurve(CurveType.D86, CurveBasis.VOLUME, (0.0, 100.0), (500.0, 800.0))
        assert "DISTILLATION.D86_CRACKING" in [i.code for i in hot.validate()]
        d1160 = DistillationCurve(CurveType.D1160, CurveBasis.VOLUME, (0.0, 100.0), (500.0, 800.0))
        assert "DISTILLATION.D1160_AET" in [i.code for i in d1160.validate()]

    def test_reconcile_noisy_data(self) -> None:
        raw = DistillationCurve(CurveType.TBP, CurveBasis.VOLUME, (10.0, 30.0, 50.0, 70.0),
                                (400.0, 450.0, 445.0, 500.0))
        fixed, issues = raw.reconcile()
        assert all(b > a for a, b in zip(fixed.temperatures, fixed.temperatures[1:], strict=False))
        assert fixed.temperatures[1] == pytest.approx(447.5, abs=0.02)  # pooled average of violators
        assert fixed.quality == DataQuality.ESTIMATED and len(issues) == 2
        clean, none = d86().reconcile()
        assert none == [] and clean.temperatures == d86().temperatures

    def test_interpolation_is_monotone_and_exact_at_data(self) -> None:
        c = d86()
        for p, t in KERO_D86:
            assert c.temperature_at(p) == pytest.approx(t + K)
        grid = np.linspace(0, 100, 201)
        temps = [c.temperature_at(float(p)) for p in grid]
        assert all(b >= a for a, b in zip(temps, temps[1:], strict=False))

    def test_percent_at_inverts_temperature_at(self) -> None:
        c = DistillationCurve.from_points("TBP", CRUDE_TBP)
        for p in (1.0, 7.5, 33.0, 64.0, 90.0, 99.0):
            assert c.percent_at(c.temperature_at(p)) == pytest.approx(p, abs=1e-6)
        assert c.percent_at(1.0) == 0.0 and c.percent_at(5000.0) == 100.0

    def test_extrapolation_flags_and_confidence(self) -> None:
        c = DistillationCurve.from_points("TBP", CRUDE_TBP)
        assert c.is_extrapolated(95.0) and not c.is_extrapolated(50.0)
        assert c.confidence_at(95.0).name == "LOW" and c.confidence_at(50.0).name == "HIGH"
        assert c.temperature_at(100.0) > c.temperature_at(80.0) > c.temperature_at(0.0)
        with pytest.raises(InsufficientDataError):
            c.temperature_at(95.0, allow_extrapolation=False)
        with pytest.raises(ValidationError):
            c.temperature_at(101.0)
        done = c.completed()
        assert 0.0 in done.percents and 100.0 in done.percents and done.quality == DataQuality.ESTIMATED
        assert any("extrapolated" in n for n in done.notes)

    def test_linear_fallback_for_sparse_data(self) -> None:
        c = DistillationCurve.from_points("TBP", [(20, 100), (60, 200)])
        assert c.model.fit is None
        assert c.temperature_at(0.0) == pytest.approx(50 + K)
        assert c.temperature_at(100.0) == pytest.approx(300 + K)
        with pytest.raises(InsufficientDataError):
            c.smoothed()

    def test_riazi_fit_recovers_known_distribution(self) -> None:
        truth = RiaziFit(t0=320.0, c0=0.1, c1=0.6, rms=0.0)
        pts = [(p, truth.temperature(p)) for p in (5, 10, 20, 30, 50, 70, 80, 90, 95)]
        fit = fit_riazi(np.array([p for p, _ in pts]), np.array([t for _, t in pts]))
        assert fit is not None and fit.rms < 0.05
        assert fit.t0 == pytest.approx(320.0, abs=0.5)
        assert fit.b == pytest.approx(1 / 0.6, rel=0.01) and fit.a > 0
        smooth = DistillationCurve(CurveType.TBP, CurveBasis.VOLUME, tuple(p for p, _ in pts),
                                   tuple(t for _, t in pts)).smoothed()
        assert max(abs(a - b) for a, b in zip(smooth.temperatures, [t for _, t in pts], strict=True)) < 0.2

    def test_to_dict(self) -> None:
        d = d86().to_dict()
        assert d["curve_type"] == "D86" and d["points"][0] == [0.0, pytest.approx(165.6)]


class TestConversions:
    @pytest.mark.parametrize("method", METHODS)
    def test_round_trip_is_exact(self, method: str) -> None:
        tbp, issues = d86_to_tbp(d86(), method)
        back, _ = tbp_to_d86(tbp, method)
        for p, t in zip(back.percents, back.temperatures, strict=True):
            assert t == pytest.approx(d86().temperature_at(p), abs=1e-6)

    def test_methods_agree_within_correlation_uncertainty(self) -> None:
        a, _ = d86_to_tbp(d86(), "daubert_1994")
        b, _ = d86_to_tbp(d86(), "riazi_daubert_1986")
        for p in (10.0, 30.0, 50.0, 70.0, 90.0):
            assert a.temperature_at(p) == pytest.approx(b.temperature_at(p), abs=6.0)

    def test_tbp_steeper_than_d86(self) -> None:
        tbp, _ = d86_to_tbp(d86())
        assert tbp.temperature_at(10) < d86().temperature_at(10)
        assert tbp.temperature_at(90) > d86().temperature_at(90)
        assert tbp.quality == DataQuality.CORRELATED and tbp.curve_type == CurveType.TBP

    def test_partial_data(self) -> None:
        tbp, issues = d86_to_tbp(DistillationCurve.from_points("D86", [(10, 177), (50, 207), (90, 243)]))
        assert set(tbp.percents) == {10.0, 30.0, 50.0, 70.0, 90.0}
        assert issues[0].code == "DISTILLATION.PARTIAL_CONVERSION"
        with pytest.raises(InsufficientDataError):
            d86_to_tbp(DistillationCurve.from_points("D86", [(60, 207), (90, 243)]))
        with pytest.raises(InsufficientDataError):
            d86_to_tbp(DistillationCurve.from_points("D86", [(55, 207), (60, 243)]), "riazi_daubert_1986")

    def test_bad_inputs(self) -> None:
        with pytest.raises(ValidationError):
            d86_to_tbp(d86(), "magic")
        with pytest.raises(ValidationError):
            tbp_to_d86(DistillationCurve.from_points("TBP", CRUDE_TBP), "magic")
        with pytest.raises(ValidationError):
            d86_to_tbp(DistillationCurve.from_points("TBP", CRUDE_TBP))
        with pytest.raises(ValidationError):
            tbp_to_d86(d86())
        mass = DistillationCurve.from_points("TBP", CRUDE_TBP, basis="mass")
        _, issues = tbp_to_d86(mass)
        assert "DISTILLATION.BASIS" in [i.code for i in issues]

    def test_maxwell_bonnell(self) -> None:
        # identity at atmospheric pressure (within the correlation's constant rounding)
        assert aet_from_subatmospheric(473.15, 101325.0) == pytest.approx(473.15, abs=0.3)
        # 200 °C at 10 mmHg ~ 349 °C AET (standard D1160 conversion)
        assert aet_from_subatmospheric(473.15, 1333.22) - K == pytest.approx(348.8, abs=0.5)
        assert subatmospheric_from_aet(aet_from_subatmospheric(500.0, 266.0), 266.0) == pytest.approx(500.0)
        assert aet_from_subatmospheric(450.0, 100.0) > aet_from_subatmospheric(450.0, 1000.0)  # < 2 mmHg branch
        with pytest.raises(ValidationError):
            aet_from_subatmospheric(-1, 100)
        with pytest.raises(ValidationError):
            subatmospheric_from_aet(500, 0)

    def test_d1160_and_simdist(self) -> None:
        vac = DistillationCurve.from_points("D1160", [(10, 250), (50, 320), (90, 400)], pressure=10,
                                            pressure_unit="mmHg")
        aet = d1160_to_aet(vac)
        assert aet.pressure is None and aet.temperatures[0] > vac.temperatures[0]
        assert d1160_to_aet(aet) is aet
        tbp, issues = to_tbp(vac)
        assert tbp.curve_type == CurveType.TBP and issues[0].code == "DISTILLATION.D1160_AS_TBP"
        with pytest.raises(ValidationError):
            d1160_to_aet(d86())
        sd = DistillationCurve.from_points("D2887", [(5, 150), (50, 300), (95, 450)])
        t, iss = to_tbp(sd)
        assert t.basis == CurveBasis.MASS and iss[0].code == "DISTILLATION.SIMDIST_AS_TBP"
        tb = DistillationCurve.from_points("TBP", CRUDE_TBP)
        assert to_tbp(tb) == (tb, [])
        with pytest.raises(ValidationError):
            to_tbp(DistillationCurve(CurveType.TBP, CurveBasis.VOLUME, (0.0, 100.0), (300.0, 400.0), pressure=1000.0))
        with pytest.raises(ValidationError):
            to_tbp(DistillationCurve(CurveType.CUSTOM, CurveBasis.VOLUME, (0.0, 100.0), (300.0, 400.0)))


class TestCurveBlending:
    def test_identical_curves_blend_to_themselves(self) -> None:
        tbp, _ = d86_to_tbp(d86())
        full = tbp.completed()
        out, _ = blend_tbp_curves([full, full], [0.3, 0.7], CurveBasis.VOLUME)
        for p in (10.0, 50.0, 90.0):
            assert out.temperature_at(p) == pytest.approx(full.temperature_at(p), abs=0.05)

    def test_two_narrow_components_give_a_step(self) -> None:
        light = DistillationCurve.from_points("TBP", [(0, 99), (50, 100), (100, 101)])
        heavy = DistillationCurve.from_points("TBP", [(0, 299), (50, 300), (100, 301)])
        out, _ = blend_tbp_curves([light, heavy], [0.25, 0.75], CurveBasis.VOLUME)
        assert out.temperature_at(20.0) == pytest.approx(100 + K, abs=1.0)
        assert out.temperature_at(30.0) == pytest.approx(300 + K, abs=1.5)
        assert out.percent_at(200 + K) == pytest.approx(25.0, abs=0.2)

    def test_blend_lies_between_components(self) -> None:
        a = DistillationCurve.from_points("TBP", [(0, 150), (50, 200), (100, 250)])
        b = DistillationCurve.from_points("TBP", [(0, 200), (50, 280), (100, 350)])
        out, _ = blend_tbp_curves([a, b], [0.5, 0.5], CurveBasis.VOLUME)
        for p in (10.0, 50.0, 90.0):
            assert a.temperature_at(p) - 1e-6 <= out.temperature_at(p) <= b.temperature_at(p) + 1e-6

    def test_d86_blend_round_trip(self) -> None:
        tbp, d, issues = blend_curves([d86(), d86()], np.array([0.5, 0.5]), np.array([0.5, 0.5]))
        assert d is not None
        for p in (10.0, 50.0, 90.0):
            assert d.temperature_at(p) == pytest.approx(d86().temperature_at(p), abs=0.1)

    def test_blend_errors(self) -> None:
        vol = DistillationCurve.from_points("TBP", CRUDE_TBP)
        mass = DistillationCurve.from_points("D2887", [(5, 150), (50, 300), (95, 450)])
        _, _, issues = blend_curves([vol, mass], np.array([0.5, 0.5]), np.array([0.5, 0.5]))
        assert issues[-1].code == "DISTILLATION.MIXED_BASIS"
        _, _, issues = blend_curves([vol, vol], None, np.array([0.5, 0.5]))
        assert issues[-1].code == "DISTILLATION.NO_FRACTIONS"
        with pytest.raises(InsufficientDataError):
            blend_tbp_curves([], [], CurveBasis.VOLUME)
        with pytest.raises(InsufficientDataError):
            blend_tbp_curves([d86()], [1.0], CurveBasis.VOLUME)
        with pytest.raises(InsufficientDataError):
            blend_tbp_curves([vol], [1.0], CurveBasis.MASS)
        tbp, d, _ = blend_curves([mass, mass], None, np.array([0.5, 0.5]))
        assert tbp is not None and d is None  # mass basis: no D86 conversion
        assert not math.isnan(tbp.temperature_at(50.0))


class TestSupportedRange:
    """A blend of curves is data-backed only where every component is inside its own data range."""

    light = DistillationCurve.from_points("TBP", [(0, 0), (10, 80), (30, 180), (50, 285), (70, 400), (90, 580)])
    heavy = DistillationCurve.from_points("TBP", [(0, 30), (10, 110), (30, 250), (50, 440), (70, 580)])

    def test_blend_carries_supported_range(self) -> None:
        out, issues = blend_tbp_curves([self.light, self.heavy], [0.6, 0.4], CurveBasis.VOLUME)
        lo, hi = out.data_range
        # both measured up to 580 °C: 0.6 * 90 + 0.4 * 70 = 82 %
        assert lo == 0.0 and hi == pytest.approx(82.0, abs=0.05)
        assert out.p_max == 100.0 and out.is_extrapolated(95.0) and not out.is_extrapolated(50.0)
        assert out.to_dict()["supported_range"] == [lo, hi]
        assert any(i.code == "DISTILLATION.TAILS_EXTRAPOLATED" and "data-backed" in i.message for i in issues)
        with pytest.raises(InsufficientDataError):
            out.temperature_at(95.0, allow_extrapolation=False)
        # derived curves keep the range
        assert out.completed().data_range == (lo, hi)
        assert out.smoothed().supported_range == (lo, hi)
        d86, _ = tbp_to_d86(out)
        assert d86.supported_range == (lo, hi)

    def test_fully_measured_components_have_no_supported_range(self) -> None:
        a = DistillationCurve.from_points("TBP", [(0, 30), (50, 100), (100, 180)])
        b = DistillationCurve.from_points("TBP", [(0, 60), (50, 150), (100, 250)])
        out, _ = blend_tbp_curves([a, b], [0.5, 0.5], CurveBasis.VOLUME)
        assert out.supported_range is None and out.data_range == (0.0, 100.0)

    def test_supported_range_survives_serialization(self, registry) -> None:
        from apb.io.serialization import material_from_dict, material_to_dict
        from apb.models.material import Material, MaterialCategory
        out, _ = blend_tbp_curves([self.light, self.heavy], [0.6, 0.4], CurveBasis.VOLUME)
        m = Material("b", "blend", MaterialCategory.BLEND)
        m.distillation.append(out)
        back, _ = material_from_dict(material_to_dict(m), registry)
        assert back.distillation[0].data_range == pytest.approx(out.data_range)
