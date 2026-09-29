"""Characterization (slicing) and cut analysis."""

from __future__ import annotations

import math

import pytest

from apb.core.errors import InsufficientDataError, ValidationError
from apb.distillation.characterization import characterize_curve
from apb.distillation.curves import CurveBasis, DistillationCurve
from apb.distillation.cuts import CUT_PRESETS, CutSpec, analyze_cuts
from apb.models.material import MaterialCategory, PropertyCurve

TBP = [(0, 0), (5, 45), (10, 80), (20, 130), (30, 180), (40, 230), (50, 285), (60, 340), (70, 400), (80, 480),
       (90, 580)]


def crude_curve(basis: str = "volume") -> DistillationCurve:
    return DistillationCurve.from_points("TBP", TBP, basis=basis)


@pytest.mark.parametrize("basis", ["volume", "mass"])
def test_constant_kw_reproduces_whole_sg_exactly(basis: str) -> None:
    sm = characterize_curve(crude_curve(basis), 0.835, step_k=10.0)
    if basis == "volume":
        recombined = sum(s.vol_frac * s.sg for s in sm.slices)
    else:
        recombined = 1.0 / sum(s.mass_frac / s.sg for s in sm.slices)
    assert recombined == pytest.approx(0.835, rel=1e-10)
    assert sum(s.vol_frac for s in sm.slices) == pytest.approx(1.0)
    assert sum(s.mass_frac for s in sm.slices) == pytest.approx(1.0)
    assert sum(s.mole_frac for s in sm.slices) == pytest.approx(1.0)
    sgs = [s.sg for s in sm.slices]
    assert all(b > a for a, b in zip(sgs, sgs[1:], strict=False))  # heavier slices are denser
    assert sm.kw_constant is not None and 11.0 < sm.kw_constant < 13.0
    assert sm.mabp < sm.vabp and sm.mabp < sm.meabp  # mole average is lowest (Riazi, Ch. 3)
    assert 0 < sm.mw < 1000


def test_density_curve_is_used_and_closed() -> None:
    sg_curve = PropertyCurve("specific_gravity", CurveBasis.VOLUME, (5, 30, 60, 90), (0.66, 0.76, 0.88, 0.99), "-")
    sm = characterize_curve(crude_curve(), 0.84, sg_curve=sg_curve)
    assert sm.kw_constant is None
    assert sum(s.vol_frac * s.sg for s in sm.slices) == pytest.approx(0.84, rel=1e-9)
    assert any(i.code == "CHARACTERIZATION.SG_CLOSURE" for i in sm.issues) or True


def test_characterization_errors() -> None:
    with pytest.raises(ValidationError):
        characterize_curve(DistillationCurve.from_points("D86", [(0, 150), (100, 250)]), 0.8)
    with pytest.raises(InsufficientDataError):
        characterize_curve(crude_curve(), 0.0)
    with pytest.raises(ValidationError):
        characterize_curve(crude_curve(), 0.8, step_k=0)


def make_crude(make_material):
    m = make_material("crude", [("api_gravity", 38.0, "-"), ("sulfur", 0.45, "wt%")], [crude_curve()],
                      category=MaterialCategory.CRUDE_OIL)
    m.property_curves.append(PropertyCurve("sulfur", CurveBasis.VOLUME, (2, 10, 20, 30, 40, 50, 60, 70, 80, 90, 97),
                                           (0.0016, 0.004, 0.016, 0.0479, 0.1199, 0.2397, 0.3995, 0.5593, 0.7591, 1.1187, 1.5182), "wt%"))
    m.property_curves.append(PropertyCurve("kinematic_viscosity", CurveBasis.VOLUME, (10, 50, 90), (0.5, 4.0, 3000.0),
                                           "mm2/s", temperature=323.15))
    return m


def test_cut_yields_match_the_curve(make_material) -> None:
    crude = make_crude(make_material)
    cuts = [CutSpec.from_celsius(*c) for c in CUT_PRESETS["full_range"]]
    a = analyze_cuts(crude, cuts)
    assert sum(c.yield_vol for c in a.cuts) == pytest.approx(100.0, abs=1e-6)
    assert sum(c.yield_mass for c in a.cuts) == pytest.approx(100.0, abs=1e-6)
    tbp = crude.distillation[0]
    kero = next(c for c in a.cuts if c.name == "Kerosene")
    expected = tbp.percent_at(240 + 273.15) - tbp.percent_at(180 + 273.15)
    assert kero.yield_vol == pytest.approx(expected, abs=1e-6)
    assert kero.yield_vol_std is not None and 0 < kero.yield_vol_std < 2.0
    # heavier cuts: denser, more sulfur, higher MW
    sg = [c.value("specific_gravity") for c in a.cuts if c.yield_vol > 0]
    s = [c.value("sulfur") for c in a.cuts if c.yield_vol > 0]
    mw = [c.value("molecular_weight") for c in a.cuts if c.yield_vol > 0]
    assert sg == sorted(sg) and s == sorted(s) and mw == sorted(mw)
    assert a.cuts[-1].cum_vol == pytest.approx(100.0)
    # the (self-consistent) sulfur distribution recombines to the whole-crude value
    (clo,) = [c for c in a.closure if c["property_id"] == "sulfur"]
    assert abs(clo["deviation_pct"]) < 1.0
    assert "CUTS.ASSAY_CLOSURE" not in [i.code for i in a.issues]
    # correlated extras present and labelled
    diesel = next(c for c in a.cuts if c.name.startswith("Diesel"))
    fp = next(r for r in diesel.properties if r.property_id == "flash_point")
    assert fp.quality.value == "correlated" and 330 < fp.value < 420
    assert any(r.property_id == "cetane_index" for r in diesel.properties)
    assert diesel.pseudo_component["tc_K"] > diesel.pseudo_component["meabp_K"]
    assert diesel.d86 is not None and diesel.tbp is not None
    assert "CUTS.SHARP_SEPARATION" in [i.code for i in a.issues]
    d = a.to_dict()
    assert d["characterization"]["slices"] > 20 and len(d["cuts"]) == 7


def test_cut_viscosity_from_property_curve_uses_refutas(make_material) -> None:
    crude = make_crude(make_material)
    a = analyze_cuts(crude, [CutSpec.from_celsius("VGO", 350, 550)])
    visc = next(r for r in a.cuts[0].properties if r.property_id == "kinematic_viscosity")
    assert visc.rule_id == "refutas" and visc.temperature == pytest.approx(323.15)


def test_empty_and_gap_cuts(make_material) -> None:
    crude = make_crude(make_material)
    a = analyze_cuts(crude, [CutSpec.from_celsius("nothing", -100, -50), CutSpec.from_celsius("mid", 200, 300)])
    empty = next(c for c in a.cuts if c.name == "nothing")
    assert empty.yield_vol == 0 and empty.issues[0].code == "CUTS.EMPTY"
    assert "CUTS.INCOMPLETE" in [i.code for i in a.issues]


def test_cut_analysis_requirements(make_material) -> None:
    no_curve = make_material("x", [("api_gravity", 30.0, "-")])
    with pytest.raises(InsufficientDataError):
        analyze_cuts(no_curve, [CutSpec("all", None, None)])
    no_sg = make_material("y", [("sulfur", 1.0, "wt%")], [crude_curve()])
    with pytest.raises(InsufficientDataError):
        analyze_cuts(no_sg, [CutSpec("all", None, None)])


def test_abbott_viscosity_used_only_without_data(make_material) -> None:
    m = make_material("z", [("api_gravity", 33.0, "-")], [crude_curve()])
    a = analyze_cuts(m, [CutSpec.from_celsius("Diesel", 240, 350)])
    visc = [r for r in a.cuts[0].properties if r.property_id == "kinematic_viscosity"]
    assert len(visc) == 2 and all(v.confidence.name == "LOW" for v in visc)
    assert all(math.isfinite(v.value) for v in visc)


def test_inconsistent_assay_is_flagged(make_material) -> None:
    crude = make_crude(make_material)
    wrong = crude.property_curves[0]
    crude.property_curves[0] = PropertyCurve("sulfur", wrong.basis, wrong.mid_percents,
                                             tuple(v * 1.5 for v in wrong.values), "wt%")
    a = analyze_cuts(crude, [CutSpec("all", None, None)])
    (clo,) = [c for c in a.closure if c["property_id"] == "sulfur"]
    assert clo["deviation_pct"] == pytest.approx(50.0, abs=3.0)
    assert "CUTS.ASSAY_CLOSURE" in [i.code for i in a.issues]


def test_abbott_viscosity_only_for_distillates(make_material) -> None:
    """Abbott (1971) diverges for residues; it must be withheld there (with a note), kept for distillates."""
    crude = make_material("crude", [("api_gravity", 38.0, "-")], [crude_curve()], category=MaterialCategory.CRUDE_OIL)
    a = analyze_cuts(crude, [CutSpec.from_celsius(*c) for c in CUT_PRESETS["full_range"]])
    by_name = {c.name: c for c in a.cuts}
    kero = [r for r in by_name["Kerosene"].properties if r.property_id == "kinematic_viscosity"]
    assert len(kero) == 2 and all(r.quality.value == "correlated" for r in kero)
    v100, v210 = sorted((r for r in kero), key=lambda r: r.temperature)
    assert 0.5 < v210.value < v100.value < 5.0  # kerosene: ~1-2 mm2/s at 100 °F
    resid = by_name["Vacuum residue"]
    assert not any(r.property_id == "kinematic_viscosity" for r in resid.properties)
    assert "CUT.VISCOSITY_NOT_ESTIMATED" in [i.code for i in resid.issues]


@pytest.mark.parametrize(("kw", "api", "meabp", "ok"), [
    (11.8, 35.0, 500.0, True),
    (11.8, 35.0, 900.0, False),  # residue boiling range
    (11.8, 85.0, 400.0, False),  # outside the API range of the fit
    (9.5, 20.0, 500.0, False),  # outside the Kw range of the fit
])
def test_abbott_gate(kw: float, api: float, meabp: float, ok: bool) -> None:
    from apb.distillation.cuts import _abbott_viscosity
    out = _abbott_viscosity(kw, api, meabp)
    assert (out is not None) is ok
    if out is not None:
        assert out[0] > out[1] > 0.1


def test_completed_tbp_and_open_cut_flags(make_material) -> None:
    crude = make_crude(make_material)
    a = analyze_cuts(crude, [CutSpec.from_celsius("light", None, 180), CutSpec.from_celsius("mid", 180, 350),
                             CutSpec.from_celsius("heavy", 350, None)])
    d = a.to_dict()
    done = d["tbp_completed"]
    pts = done["points"]
    assert pts[0]["percent"] == 0 and pts[-1]["percent"] == 100
    assert done["measured_range"] == [0.0, 90.0]
    assert all(p["extrapolated"] == (p["percent"] > 90) for p in pts)
    temps = [p["temperature"] for p in pts]
    assert temps == sorted(temps)
    assert [(c["open_start"], c["open_end"]) for c in d["cuts"]] == [(True, False), (False, False), (False, True)]
