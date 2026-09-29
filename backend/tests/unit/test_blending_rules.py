"""Blending rules: index transforms, domains and literature behaviour."""

from __future__ import annotations

import math

import numpy as np
import pytest

from apb.blending.rules import BlendRule, RuleKind, RuleRegistry, blend_with_interactions
from apb.core.errors import NotFoundError, ValidationError

RULES = RuleRegistry()
INDEX_RULES = [r for r in RULES.all() if r.kind == RuleKind.INDEX]
SAMPLE_VALUES = {"molar_mass": 150.0, "refutas": 12.0, "chevron_viscosity": 12.0, "arrhenius_mole": 3.0,
                 "chevron_rvp": 55.0, "wickey_chittenden": 330.0, "hu_burns_flash": 330.0, "hu_burns_pour": 260.0,
                 "hu_burns_cloud": 265.0, "lorentz_lorenz": 1.45, "le_chatelier": 5.0, "log_mass": 70.0}


@pytest.mark.parametrize("rule", INDEX_RULES, ids=lambda r: r.id)
def test_index_inverse(rule: BlendRule) -> None:
    x = SAMPLE_VALUES[rule.id]
    assert rule.value_from_index(rule.index(x)) == pytest.approx(x, rel=1e-9)
    # blending a component with itself returns the value
    assert rule.blend(np.array([x, x]), np.array([0.4, 0.6])) == pytest.approx(x, rel=1e-9)


def test_linear_rules() -> None:
    lin = RULES.get("linear_volume")
    assert lin.blend(np.array([1.0, 3.0]), np.array([0.25, 0.75])) == pytest.approx(2.5)
    assert lin.index(5.0) == 5.0 and lin.value_from_index(5.0) == 5.0


def test_refutas_literature_behaviour() -> None:
    # 50/50 mass blend of 1 cSt and 1000 cSt is far below the arithmetic mean (strongly non-linear)
    refutas = RULES.get("refutas")
    nu = refutas.blend(np.array([1.0, 1000.0]), np.array([0.5, 0.5]))
    assert 5.0 < nu < 50.0
    # independent hand calculation of the VBN formula
    vbn = [14.534 * math.log(math.log(v + 0.8)) + 10.975 for v in (1.0, 1000.0)]
    expected = math.exp(math.exp((0.5 * sum(vbn) - 10.975) / 14.534)) - 0.8
    assert nu == pytest.approx(expected, rel=1e-12)


def test_flash_point_indices_agree_and_are_dominated_by_volatile_component() -> None:
    wc, hb = RULES.get("wickey_chittenden"), RULES.get("hu_burns_flash")
    t = np.array([311.0, 373.0])  # 38 °C and 100 °C
    f = np.array([0.5, 0.5])
    a, b = wc.blend(t, f), hb.blend(t, f)
    assert abs(a - b) < 5.0  # two independent literature indices
    assert a < 0.5 * (311.0 + 373.0) - 20.0  # well below the linear average


def test_pour_cloud_indices_bounded() -> None:
    for rid in ("hu_burns_pour", "hu_burns_cloud"):
        r = RULES.get(rid)
        v = r.blend(np.array([250.0, 280.0]), np.array([0.5, 0.5]))
        assert 265.0 < v < 280.0  # skewed towards the higher (waxier) component


def test_rvp_index() -> None:
    r = RULES.get("chevron_rvp")
    v = r.blend(np.array([30.0, 356.0]), np.array([0.9, 0.1]))
    assert v == pytest.approx((0.9 * 30**1.25 + 0.1 * 356**1.25) ** 0.8, rel=1e-12)


def test_le_chatelier() -> None:
    # 50/50 methane (5.0) and propane (2.1): 1/L = 0.5/5 + 0.5/2.1
    v = RULES.get("le_chatelier").blend(np.array([5.0, 2.1]), np.array([0.5, 0.5]))
    assert v == pytest.approx(1 / (0.5 / 5.0 + 0.5 / 2.1))


def test_domains() -> None:
    with pytest.raises(ValidationError) as e:
        RULES.get("refutas").blend(np.array([0.1, 5.0]), np.array([0.5, 0.5]))
    assert e.value.code == "RULE.DOMAIN"
    assert not RULES.get("refutas").in_domain(math.nan)
    lim = BlendRule("t", "t", RuleKind.LINEAR, None, domain_max=1.0)
    assert not lim.in_domain(2.0) and lim.in_domain(0.5)
    with pytest.raises(ValidationError):
        RULES.get("chevron_viscosity").value_from_index(1.5)
    with pytest.raises(ValidationError):
        RULES.get("wickey_chittenden").value_from_index(-1.0)
    with pytest.raises(ValidationError):
        RULES.get("lorentz_lorenz").value_from_index(1.2)
    with pytest.raises(ValidationError):
        RULES.get("interaction_volume").blend(np.array([1.0]), np.array([1.0]))


def test_interactions() -> None:
    coeffs = np.array([[0.0, 4.0], [4.0, 0.0]])
    v = blend_with_interactions(np.array([90.0, 100.0]), np.array([0.5, 0.5]), coeffs)
    assert v == pytest.approx(95.0 + 4.0 * 0.25)


def test_registry() -> None:
    reg = RuleRegistry()
    with pytest.raises(NotFoundError):
        reg.get("nope")
    with pytest.raises(ValidationError):
        reg.register(reg.get("linear_mass"))
    reg.register(reg.get("linear_mass"), replace=True)
    assert "linear_mass" in reg
    assert reg.get("refutas").to_dict()["basis"] == "mass"
