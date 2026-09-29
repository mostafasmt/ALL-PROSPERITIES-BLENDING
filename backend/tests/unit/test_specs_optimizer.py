"""Specification compliance and blend optimisation."""

from __future__ import annotations

import itertools

import numpy as np
import pytest

from apb.blending.engine import BlendComponent
from apb.blending.optimizer import OptComponent, OptProblem, optimize_blend
from apb.blending.specs import BUILTIN_SPECS, Specification, SpecLimit, check_specification
from apb.core.errors import ValidationError


@pytest.fixture
def stocks(make_material):
    def m(mid, dens, ron, mon, rvp, benz, sulfur=1.0):
        return make_material(mid, [("density", dens, "kg/m3", {"temperature": 15}), ("ron", ron, "-"),
                                   ("mon", mon, "-"), ("rvp", rvp, "kPa"), ("benzene", benz, "vol%"),
                                   ("sulfur", sulfur, "mg/kg")])
    return [m("reformate", 820, 98, 88, 30, 3.0), m("fcc", 740, 92, 80, 50, 0.8, 30.0),
            m("alkylate", 700, 95, 93, 35, 0.0, 2.0), m("butane", 584, 93, 90, 356, 0.0)]


def test_spec_verdicts(engine, stocks) -> None:
    r = engine.blend([BlendComponent(stocks[0], 50, "vol%"), BlendComponent(stocks[2], 50, "vol%")])
    spec = Specification("t", "t", (
        SpecLimit("ron", 95.0),  # 96.5 -> pass or marginal depending on uncertainty
        SpecLimit("rvp", None, 20.0),  # fail
        SpecLimit("smoke_point", 20.0),  # unknown (no data)
        SpecLimit("benzene", None, 5.0, basis="volume"),
        SpecLimit("density", 700.0, 800.0, 288.15),
        SpecLimit("benzene", None, 5.0, basis="mass"),  # basis mismatch -> unknown
    ))
    rep = check_specification(r, spec)
    st = [c.status for c in rep.checks]
    assert st[0] in ("pass", "marginal") and st[1] == "fail" and st[2] == "unknown" and st[3] == "pass"
    assert st[4] == "pass" and st[5] == "unknown" and "basis" in rep.checks[5].message
    assert rep.status == "fail"
    assert rep.to_dict()["checks"][1]["margin"] < 0


def test_marginal_uses_uncertainty(engine, stocks) -> None:
    r = engine.blend([BlendComponent(stocks[0], 50, "vol%"), BlendComponent(stocks[2], 50, "vol%")])
    ron = r.value("ron")  # 96.5, method uncertainty 1.0 -> U(k=2) = 2
    rep = check_specification(r, Specification("t", "t", (SpecLimit("ron", ron - 1.0),)))
    assert rep.checks[0].status == "marginal" and rep.status == "marginal"
    rep2 = check_specification(r, Specification("t", "t", (SpecLimit("ron", ron - 5.0),)))
    assert rep2.status == "pass"
    # component RONs carry no stated uncertainty: the band is a lower bound and the check says so
    assert rep2.checks[0].uncertainty_lower_bound and "lower bound" in rep2.checks[0].message
    on_limit = check_specification(r, Specification("t", "t", (SpecLimit("ron", None, ron),)), coverage=0.0)
    assert on_limit.checks[0].status == "pass"  # exactly on the limit is on-spec


def test_range_verdicts(engine, stocks, make_material) -> None:
    nodata = make_material("x", [("density", 750, "kg/m3", {"temperature": 15})])
    r = engine.blend([BlendComponent(stocks[0], 80, "vol%"), BlendComponent(nodata, 20, "vol%")])
    s = r.get("sulfur")
    assert s.status == "range"
    assert check_specification(r, Specification("t", "t", (SpecLimit("sulfur", None, 50.0),))).status == "pass"
    assert check_specification(r, Specification("t", "t", (SpecLimit("sulfur", 60.0),))).status == "fail"
    assert check_specification(r, Specification("t", "t", (SpecLimit("sulfur", None, 1.0),))).status == "unknown"


def test_material_target_and_builtin_specs(stocks, registry) -> None:
    rep = check_specification(stocks[0], BUILTIN_SPECS["en228_gasoline"])
    assert rep.checks[0].property_id == "ron" and rep.checks[0].status == "pass"
    for spec in BUILTIN_SPECS.values():
        d = spec.to_dict(registry)
        assert d["limits"] and "verify" in d["disclaimer"]


def brute_force(stocks, costs, cons, step=0.01):
    """Grid search over volume fractions (reference solution for the LP)."""
    best = None
    grid = np.arange(0, 1 + 1e-9, step)
    for x in itertools.product(grid, repeat=len(stocks) - 1):
        last = 1 - sum(x)
        if last < -1e-9:
            continue
        v = np.array([*x, max(last, 0.0)])
        dens = np.array([s.value("density", 288.15) for s in stocks])
        ron = v @ [s.value("ron") for s in stocks]
        rvp = (v @ [s.value("rvp") ** 1.25 for s in stocks]) ** 0.8
        benz = v @ [s.value("benzene") for s in stocks]
        w = v * dens / (v @ dens)
        sul = w @ [s.value("sulfur") for s in stocks]
        if ron < cons["ron"] or not (cons["rvp"][0] <= rvp <= cons["rvp"][1]) or benz > cons["benz"] or \
                sul > cons["sulfur"] or v[3] > 0.1:
            continue
        c = v @ costs
        if best is None or c < best[0]:
            best = (c, v)
    return best


def test_lp_matches_brute_force(engine, stocks) -> None:
    costs = np.array([600.0, 520.0, 700.0, 350.0])
    cons = {"ron": 95.0, "rvp": (45.0, 60.0), "benz": 1.0, "sulfur": 10e-4}
    comps = [OptComponent(s, c, max_amount=0.1 if s.id == "butane" else None) for s, c in zip(stocks, costs, strict=True)]
    limits = [SpecLimit("ron", 95.0), SpecLimit("rvp", 45.0, 60.0), SpecLimit("benzene", None, 1.0, basis="volume"),
              SpecLimit("sulfur", None, 10e-4)]
    res = optimize_blend(OptProblem(comps, limits), engine)
    assert res.status == "optimal"
    ref = brute_force(stocks, costs, cons)
    assert res.cost <= ref[0] + 1e-6  # LP is at least as good as any grid point
    assert res.cost == pytest.approx(ref[0], rel=0.01)
    # verification by the full engine
    assert all(c.satisfied for c in res.constraints)
    assert any(c.binding for c in res.constraints)
    assert sum(res.fractions.values()) == pytest.approx(1.0)
    assert res.to_dict()["verification"]["properties"]


def test_infeasible_diagnosis(engine, stocks) -> None:
    res = optimize_blend(OptProblem([OptComponent(s, 1.0) for s in stocks],
                                    [SpecLimit("ron", 99.0), SpecLimit("benzene", None, 1.0, basis="volume")]), engine)
    assert res.status == "infeasible"
    ron = next(c for c in res.constraints if c.property_id == "ron")
    assert ron.relaxation_needed and ron.relaxation_needed > 0
    assert "ron" in res.message


def test_api_and_aki_constraints_and_post_checks(engine, stocks, make_material) -> None:
    res = optimize_blend(OptProblem([OptComponent(s, i + 1.0) for i, s in enumerate(stocks)],
                                    [SpecLimit("api_gravity", 55.0), SpecLimit("aki", 90.0),
                                     SpecLimit("cetane_index", 40.0)], basis="mass", total_amount=1000.0), engine)
    assert res.status == "optimal"
    api = next(c for c in res.constraints if c.property_id == "api_gravity")
    assert api.verified_value >= 55.0 - 1e-6
    aki = next(c for c in res.constraints if c.property_id == "aki")
    assert aki.verified_value >= 90.0 - 1e-6
    post = next(c for c in res.constraints if c.property_id == "cetane_index")
    assert post.kind == "post_check"
    assert sum(res.amounts.values()) == pytest.approx(1000.0)


def test_component_without_data_is_excluded(engine, stocks, make_material) -> None:
    unknown = make_material("mystery", [("density", 700, "kg/m3", {"temperature": 15}), ("ron", 110.0, "-")])
    res = optimize_blend(OptProblem([OptComponent(s, 600.0) for s in stocks] + [OptComponent(unknown, 1.0)],
                                    [SpecLimit("rvp", None, 60.0)]), engine)
    assert res.amounts["mystery"] == 0.0
    assert any(i.code == "OPT.COMPONENT_EXCLUDED" for i in res.issues)
    with pytest.raises(ValidationError):
        optimize_blend(OptProblem([OptComponent(unknown, 1.0, min_amount=0.5)], [SpecLimit("rvp", None, 60.0)]),
                       engine)


def test_optimizer_input_validation(engine, stocks) -> None:
    with pytest.raises(ValidationError):
        optimize_blend(OptProblem([], []), engine)
    with pytest.raises(ValidationError):
        optimize_blend(OptProblem([OptComponent(stocks[0])], [], basis="weird"), engine)
    with pytest.raises(ValidationError):
        optimize_blend(OptProblem([OptComponent(stocks[0])], [], total_amount=0), engine)
    with pytest.raises(ValidationError):
        optimize_blend(OptProblem([OptComponent(stocks[0], min_amount=2, max_amount=1)], []), engine)
