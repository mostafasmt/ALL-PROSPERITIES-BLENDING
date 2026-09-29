"""Property-based tests (Hypothesis): invariants that must hold for ANY valid input."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from apb.blending.engine import BlendComponent, BlendEngine, BlendOptions
from apb.blending.rules import RuleKind, RuleRegistry
from apb.core.numerics import isotonic_increasing
from apb.core.units import DIMENSIONS, convert
from apb.distillation.curves import DistillationCurve
from apb.models.material import Material, MaterialCategory, make_value
from apb.properties import default_registry
from apb.reactions.reactors import ReactionSpec, conversion_reactor
from apb.reactions.stoichiometry import parse_reaction

REG = default_registry()
ENGINE = BlendEngine(REG)
RULES = RuleRegistry()
SETTINGS = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])

# value ranges inside each index rule's domain
DOMAINS = {"molar_mass": (20, 1000), "refutas": (0.3, 1e5), "chevron_viscosity": (0.01, 1e5),
           "arrhenius_mole": (0.01, 1e4), "chevron_rvp": (0.1, 1000), "wickey_chittenden": (200, 600),
           "hu_burns_flash": (200, 600), "hu_burns_pour": (150, 400), "hu_burns_cloud": (150, 400),
           "lorentz_lorenz": (1.0001, 2.0), "le_chatelier": (0.5, 50)}


@SETTINGS
@given(st.sampled_from(sorted(DOMAINS)), st.lists(st.floats(0, 1), min_size=2, max_size=6), st.data())
def test_index_rules_are_bounded_means(rule_id, raw_w, data) -> None:
    """For every monotone index rule the blend lies between the min and max component value."""
    assume(sum(raw_w) > 1e-6)
    lo, hi = DOMAINS[rule_id]
    xs = np.array([data.draw(st.floats(lo, hi)) for _ in raw_w])
    w = np.array(raw_w) / sum(raw_w)
    rule = RULES.get(rule_id)
    y = rule.blend(xs, w)
    tol = 1e-9 * max(1.0, abs(xs).max())
    assert xs.min() - tol <= y <= xs.max() + tol
    # permutation invariance
    perm = np.random.default_rng(0).permutation(len(xs))
    assert rule.blend(xs[perm], w[perm]) == np.float64(y) or math.isclose(rule.blend(xs[perm], w[perm]), y,
                                                                          rel_tol=1e-9)


@SETTINGS
@given(st.sampled_from([u for d in DIMENSIONS.values() for u in d.units]), st.floats(-1e3, 1e6))
def test_unit_round_trip(unit, value) -> None:
    for d in DIMENSIONS.values():
        if unit in d.units:
            there = convert(value, unit, d.reference_unit)
            back = convert(there, d.reference_unit, unit)
            assert math.isclose(back, value, rel_tol=1e-9, abs_tol=1e-9)
            break


@SETTINGS
@given(st.lists(st.floats(-1e3, 1e3), min_size=1, max_size=40))
def test_isotonic_regression_is_monotone_and_mean_preserving(ys) -> None:
    out = isotonic_increasing(ys)
    assert all(b >= a - 1e-9 for a, b in zip(out, out[1:], strict=False))
    assert math.isclose(sum(out), sum(ys), rel_tol=1e-9, abs_tol=1e-6)


@SETTINGS
@given(st.floats(250, 400), st.lists(st.floats(1, 60), min_size=3, max_size=10))
def test_curve_interpolation_monotone_and_invertible(t0, steps) -> None:
    temps = np.cumsum([t0, *steps])
    pcts = np.linspace(0, 100, len(temps))
    c = DistillationCurve.from_points("TBP", list(zip(pcts, temps - 273.15, strict=True)))
    grid = [c.temperature_at(p) for p in np.linspace(0, 100, 51)]
    assert all(b >= a - 1e-9 for a, b in zip(grid, grid[1:], strict=False))
    for p in (5.0, 37.0, 81.0):
        assert math.isclose(c.percent_at(c.temperature_at(p)), p, abs_tol=1e-5)


def _mat(i, rho, s, mw):
    m = Material(f"m{i}", f"m{i}", MaterialCategory.BLENDSTOCK)
    for pid, v, u in (("density", rho, "kg/m3"), ("sulfur", s, "wt%"), ("molecular_weight", mw, "g/mol")):
        pv, _ = make_value(REG, pid, v, u, temperature=15 if pid == "density" else None, temperature_unit="degC")
        m.properties.add(pv)
    return m


@SETTINGS
@given(st.lists(st.tuples(st.floats(600, 1000), st.floats(0, 5), st.floats(50, 800), st.floats(0.01, 10)),
                min_size=2, max_size=5))
def test_blend_conserves_mass_of_sulfur_and_moles(comps) -> None:
    mats = [_mat(i, rho, s, mw) for i, (rho, s, mw, _) in enumerate(comps)]
    masses = [c[3] for c in comps]
    r = ENGINE.blend([BlendComponent(m, kg, "kg") for m, kg in zip(mats, masses, strict=True)],
                     BlendOptions(properties=["sulfur", "molecular_weight", "density"], uncertainty="none"))
    total = sum(masses)
    s_mass = sum(kg * c[1] / 100 for kg, c in zip(masses, comps, strict=True))
    assert math.isclose(r.value("sulfur") / 100 * total, s_mass, rel_tol=1e-9, abs_tol=1e-12)
    moles = sum(kg / c[2] for kg, c in zip(masses, comps, strict=True))
    assert math.isclose(total / r.value("molecular_weight"), moles, rel_tol=1e-9)
    vol = sum(kg / c[0] for kg, c in zip(masses, comps, strict=True))
    assert math.isclose(r.value("density", 288.15), total / vol, rel_tol=1e-9)


@SETTINGS
@given(st.floats(0.01, 100), st.floats(0.01, 100), st.floats(0.0, 1.0))
def test_reactor_conserves_elements(ch4, o2, conv) -> None:
    rx = parse_reaction("CH4 + 2 O2 -> CO2 + 2 H2O")
    limit = min(ch4, o2 / 2) / ch4
    r = conversion_reactor({"CH4": ch4, "O2": o2}, [ReactionSpec(rx, conv * limit, "CH4")])
    for el, v in r.element_balance.items():
        assert math.isclose(v["in"], v["out"], rel_tol=1e-9, abs_tol=1e-12), el
    assert math.isclose(r.mass_in, r.mass_out, rel_tol=1e-12)
    assert all(n >= -1e-12 for n in r.outlet.values())


def test_every_rule_kind_is_known() -> None:
    assert {r.kind for r in RULES.all()} <= set(RuleKind)
