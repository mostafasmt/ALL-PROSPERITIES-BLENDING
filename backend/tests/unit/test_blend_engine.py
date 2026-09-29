"""Blend engine behaviour with independently hand-calculated expectations."""

from __future__ import annotations

import math

import numpy as np
import pytest

from apb.blending.basis import classify_amount_unit
from apb.blending.engine import BlendComponent, BlendOptions, BlendRecipe
from apb.core.errors import ValidationError
from apb.core.provenance import Confidence, DataQuality
from apb.distillation.curves import DistillationCurve
from apb.models.material import MaterialCategory, Phase, make_value

K = 273.15


@pytest.fixture
def a(make_material):
    return make_material("a", [("density", 800.0, "kg/m3", {"temperature": 15, "uncertainty": 0.4}),
                               ("sulfur", 10.0, "mg/kg", {"uncertainty": 1.0}), ("molecular_weight", 150.0, "g/mol"),
                               ("kinematic_viscosity", 2.0, "cSt", {"temperature": 40}),
                               ("kinematic_viscosity", 0.9, "cSt", {"temperature": 100}),
                               ("flash_point", 45.0, "degC"), ("ron", 90.0, "-"), ("mon", 80.0, "-"),
                               ("carbon", 86.0, "wt%"), ("hydrogen", 14.0, "wt%"), ("aromatics", 20.0, "vol%"),
                               ("autoignition_temperature", 230.0, "degC"), ("hhv", 45.8, "MJ/kg")])


@pytest.fixture
def b(make_material):
    return make_material("b", [("api_gravity", 20.0, "-"), ("sulfur", 0.5, "wt%"), ("molecular_weight", 250.0, "g/mol"),
                               ("kinematic_viscosity", 10.0, "cSt", {"temperature": 40}),
                               ("flash_point", 90.0, "degC"), ("ron", 95.0, "-"), ("mon", 85.0, "-"),
                               ("carbon", 88.0, "wt%"), ("hydrogen", 11.0, "wt%"), ("aromatics", 60.0, "vol%"),
                               ("autoignition_temperature", 250.0, "degC"), ("hhv", 44.0, "MJ/kg")])


def rho_b() -> float:
    sg = 141.5 / (20.0 + 131.5)
    from apb.correlations.petroleum import density_at
    return density_at(sg * 999.016, (60 + 459.67) / 1.8, 288.15, "refined")


def test_volume_blend_hand_calculation(engine, a, b) -> None:
    r = engine.blend([BlendComponent(a, 60, "vol%"), BlendComponent(b, 40, "vol%")])
    rb = rho_b()
    # density: volume-linear
    assert r.value("density", 288.15) == pytest.approx(0.6 * 800 + 0.4 * rb, rel=1e-12)
    # sulfur: mass-weighted using volume -> mass conversion with densities
    w = np.array([0.6 * 800, 0.4 * rb]) / (0.6 * 800 + 0.4 * rb)
    assert r.value("sulfur") == pytest.approx(w[0] * 0.001 + w[1] * 0.5, rel=1e-12)
    # MW: number average
    assert r.value("molecular_weight") == pytest.approx(1 / (w[0] / 150 + w[1] / 250), rel=1e-12)
    # API is NOT volume-averaged: computed from blended SG
    sg_blend = r.value("specific_gravity")
    assert r.value("api_gravity") == pytest.approx(141.5 / sg_blend - 131.5, rel=1e-12)
    api_a = 141.5 / (800 / 999.016) - 131.5  # approx (15 vs 60 °F neglected in this comparison)
    assert abs(r.value("api_gravity") - (0.6 * api_a + 0.4 * 20.0)) > 0.1
    # derived: AKI and C/H from blended primitives
    assert r.value("aki") == pytest.approx((r.value("ron") + r.value("mon")) / 2)
    assert r.value("carbon_hydrogen_ratio") == pytest.approx(r.value("carbon") / r.value("hydrogen"))
    assert r.value("octane_sensitivity") == pytest.approx(r.value("ron") - r.value("mon"))
    # composition in vol% blends by volume
    assert r.value("aromatics") == pytest.approx(0.6 * 20 + 0.4 * 60)
    assert r.get("aromatics").unit == "vol%"
    # viscosity at 40 °C with Refutas (mass basis)
    vbn = [14.534 * math.log(math.log(v + 0.8)) + 10.975 for v in (2.0, 10.0)]
    nu = math.exp(math.exp((w[0] * vbn[0] + w[1] * vbn[1] - 10.975) / 14.534)) - 0.8
    assert r.value("kinematic_viscosity", 313.15) == pytest.approx(nu, rel=1e-12)
    # b has no viscosity at 100 °C and only one temperature -> range, with explanation
    v100 = r.get("kinematic_viscosity", 373.15)
    assert v100.status == "range" and v100.low < v100.high
    assert any(i.code == "BLEND.VISCOSITY_TEMPERATURE" for i in v100.issues)
    # AIT is safety-critical and not blendable
    ait = r.get("autoignition_temperature")
    assert ait.status == "not_blendable" and ait.value is None
    assert any(i.code == "BLEND.SAFETY_GUIDANCE" for i in ait.issues)
    # provenance
    s = r.get("sulfur")
    assert s.quality == DataQuality.CALCULATED and s.confidence == Confidence.HIGH
    assert s.trace.inputs[0].material_id == "a" and s.trace.parameters["basis"] == "mass"
    assert r.material.properties.value("sulfur") == pytest.approx(s.value)
    assert r.to_dict()["properties"]


def test_uncertainty_propagation(engine, a, b) -> None:
    r = engine.blend([BlendComponent(a, 60, "vol%"), BlendComponent(b, 40, "vol%")])
    rho = r.get("density", 288.15)
    # linear: sqrt((0.6*0.4)^2 + method^2); b has no uncertainty -> flagged as lower bound
    method = 0.001 * rho.value
    assert rho.uncertainty.std == pytest.approx(math.hypot(0.6 * 0.4, method), rel=1e-6)
    assert "LOWER BOUND" in rho.uncertainty.basis and rho.uncertainty.lower_bound
    assert rho.to_dict()["uncertainty"]["lower_bound"] is True
    mc = engine.blend([BlendComponent(a, 60, "vol%"), BlendComponent(b, 40, "vol%")],
                      BlendOptions(uncertainty="monte_carlo", mc_samples=4000, properties=["density"]))
    mrho = mc.get("density", 288.15)
    assert mrho.uncertainty.std == pytest.approx(rho.uncertainty.std, rel=0.1)
    assert mrho.uncertainty.low < mrho.value < mrho.uncertainty.high
    assert mrho.uncertainty.lower_bound
    none = engine.blend([BlendComponent(a, 60, "vol%"), BlendComponent(b, 40, "vol%")],
                        BlendOptions(uncertainty="none", properties=["density"]))
    assert none.get("density", 288.15).uncertainty is None


def test_missing_data_policies(engine, a, make_material) -> None:
    c = make_material("c", [("density", 850.0, "kg/m3", {"temperature": 15})])
    r = engine.blend([BlendComponent(a, 80, "vol%"), BlendComponent(c, 20, "vol%")])
    s = r.get("sulfur")
    assert s.status == "range" and s.value is None and s.missing_components == ["c"]
    assert s.low < s.high and s.confidence == Confidence.LOW
    mostly_missing = engine.blend([BlendComponent(a, 20, "vol%"), BlendComponent(c, 80, "vol%")])
    assert mostly_missing.get("sulfur").status == "missing"
    skip = engine.blend([BlendComponent(a, 80, "vol%"), BlendComponent(c, 20, "vol%")],
                        BlendOptions(missing_data="skip"))
    assert skip.get("sulfur").status == "missing"
    req = engine.blend([BlendComponent(a, 80, "vol%"), BlendComponent(c, 20, "vol%")],
                       BlendOptions(properties=["smoke_point", "density"]))
    assert req.get("smoke_point").status == "missing"


def test_mixed_composition_basis_is_refused(engine, a, make_material) -> None:
    c = make_material("c", [("density", 850.0, "kg/m3", {"temperature": 15}), ("aromatics", 30.0, "wt%")])
    r = engine.blend([BlendComponent(a, 50, "vol%"), BlendComponent(c, 50, "vol%")])
    arom = r.get("aromatics")
    assert arom.status == "error" and arom.issues[-1].code == "BLEND.MIXED_BASIS"


def test_rule_domain_error_and_alternative_rule(engine, make_material) -> None:
    thin = make_material("thin", [("density", 600, "kg/m3", {"temperature": 15}),
                                  ("kinematic_viscosity", 0.15, "cSt", {"temperature": 40})])
    thick = make_material("thick", [("density", 900, "kg/m3", {"temperature": 15}),
                                    ("kinematic_viscosity", 5.0, "cSt", {"temperature": 40})])
    r = engine.blend([BlendComponent(thin, 50, "vol%"), BlendComponent(thick, 50, "vol%")])
    assert r.get("kinematic_viscosity").status == "error"
    alt = engine.blend([BlendComponent(thin, 50, "vol%"), BlendComponent(thick, 50, "vol%")],
                       BlendOptions(rule_overrides={"kinematic_viscosity": "chevron_viscosity"}))
    kv = alt.get("kinematic_viscosity")
    assert kv.status == "calculated" and 0.15 < kv.value < 5.0
    assert any(i.code == "BLEND.ALTERNATIVE_RULE" for i in kv.issues)
    lin = engine.blend([BlendComponent(thin, 50, "vol%"), BlendComponent(thick, 50, "vol%")],
                       BlendOptions(rule_overrides={"kinematic_viscosity": "linear_volume"}))
    assert lin.get("kinematic_viscosity").confidence == Confidence.LOW


def test_d341_conversion_to_common_temperature(engine, a, b) -> None:
    r = engine.blend([BlendComponent(a, 50, "wt%"), BlendComponent(b, 50, "wt%")],
                     BlendOptions(temperatures={"kinematic_viscosity": [323.15]}))
    kv = r.get("kinematic_viscosity", 323.15)
    assert kv.status == "range"  # b has only one temperature
    assert any(i.code == "BLEND.D341_CONVERTED" for i in kv.issues)
    assert kv.trace.children  # the D341 sub-trace of component a


def test_measured_override(engine, a, b, registry) -> None:
    meas, _ = make_value(registry, "flash_point", 40.0, "degC", uncertainty=1.0, uncertainty_unit="K")
    r = engine.blend([BlendComponent(a, 60, "vol%"), BlendComponent(b, 40, "vol%")],
                     BlendOptions(measured={"flash_point": meas}))
    fp = r.get("flash_point")
    assert fp.status == "measured" and fp.value == pytest.approx(313.15)
    assert fp.calculated_value is not None
    assert any(i.code == "BLEND.MEASUREMENT_DEVIATION" for i in fp.issues)
    smoke, _ = make_value(registry, "smoke_point", 20, "mm")
    r2 = engine.blend([BlendComponent(a, 60, "vol%"), BlendComponent(b, 40, "vol%")],
                      BlendOptions(measured={"smoke_point": smoke}, properties=["density"]))
    assert r2.get("smoke_point").status == "measured"


def test_interaction_rule(engine, a, b) -> None:
    opts = BlendOptions(rule_overrides={"ron": "interaction_volume"}, interaction_coefficients={"ron": {"a|b": 6.0}},
                        properties=["ron", "density"])
    r = engine.blend([BlendComponent(a, 50, "vol%"), BlendComponent(b, 50, "vol%")], opts)
    assert r.value("ron") == pytest.approx(92.5 + 6.0 * 0.25)
    no_coeff = engine.blend([BlendComponent(a, 50, "vol%"), BlendComponent(b, 50, "vol%")],
                            BlendOptions(rule_overrides={"ron": "interaction_volume"}, properties=["ron"]))
    assert any(i.code == "BLEND.NO_INTERACTIONS" for i in no_coeff.get("ron").issues)


def test_aromaticity_carbon_weighting(engine, make_material) -> None:
    x = make_material("x", [("density", 900, "kg/m3", {"temperature": 15}), ("aromaticity", 0.4, "-"),
                            ("carbon", 90.0, "wt%")])
    y = make_material("y", [("density", 800, "kg/m3", {"temperature": 15}), ("aromaticity", 0.1, "-"),
                            ("carbon", 80.0, "wt%")])
    r = engine.blend([BlendComponent(x, 50, "wt%"), BlendComponent(y, 50, "wt%")])
    assert r.value("aromaticity") == pytest.approx((0.5 * 90 * 0.4 + 0.5 * 80 * 0.1) / (0.5 * 90 + 0.5 * 80))
    z = make_material("z", [("density", 800, "kg/m3", {"temperature": 15}), ("aromaticity", 0.1, "-")])
    r2 = engine.blend([BlendComponent(x, 50, "wt%"), BlendComponent(z, 50, "wt%")])
    assert r2.value("aromaticity") == pytest.approx(0.25)
    assert r2.get("aromaticity").confidence <= Confidence.MEDIUM


def test_recursive_blend_equals_flat_blend_for_linear_properties(engine, a, b, make_material) -> None:
    c = make_material("c", [("density", 870, "kg/m3", {"temperature": 15}), ("sulfur", 0.2, "wt%"),
                            ("molecular_weight", 200.0, "g/mol")])
    inner = BlendRecipe("inner", "inner", [BlendComponent(a, 30, "kg"), BlendComponent(b, 20, "kg")])
    nested = engine.blend(BlendRecipe("outer", "outer", [BlendComponent(inner, 50, "kg"), BlendComponent(c, 50, "kg")]))
    flat = engine.blend([BlendComponent(a, 30, "kg"), BlendComponent(b, 20, "kg"), BlendComponent(c, 50, "kg")])
    for pid in ("sulfur", "molecular_weight"):
        assert nested.value(pid) == pytest.approx(flat.value(pid), rel=1e-10)
    assert nested.value("density", 288.15) == pytest.approx(flat.value("density", 288.15), rel=1e-10)
    assert nested.children and nested.children[0].id == "inner"
    assert nested.material.trace.children  # traceability to the inner blend
    assert nested.fractions.total_mass == pytest.approx(100.0)


def test_cycle_and_depth_detection(engine, a) -> None:
    r1 = BlendRecipe("r1", "r1", [])
    r1.components = [BlendComponent(r1, 1, "kg")]
    with pytest.raises(ValidationError) as e:
        engine.blend(r1)
    assert e.value.code == "BLEND.CYCLE"
    deep = BlendRecipe("d0", "d0", [BlendComponent(a, 1, "kg")])
    for i in range(1, 4):
        deep = BlendRecipe(f"d{i}", f"d{i}", [BlendComponent(deep, 1, "kg")])
    with pytest.raises(ValidationError) as e:
        engine.blend(deep, BlendOptions(max_depth=2))
    assert e.value.code == "BLEND.DEPTH"


@pytest.mark.parametrize("units,amounts,code", [
    (["vol%", "vol%"], [50, 40], "BLEND.FRACTION_SUM"),
    (["vol%", "wt%"], [50, 50], "BLEND.MIXED_BASES"),
    (["vol%", "kg"], [50, 50], "BLEND.MIXED_AMOUNTS"),
    (["%", "%"], [50, 50], "BLEND.AMBIGUOUS_BASIS"),
    (["kg", "kg"], [0, 0], "BLEND.ZERO"),
    (["kg", "kg"], [-1, 2], "FLOW.NEGATIVE"),
])
def test_recipe_validation(engine, a, b, units, amounts, code) -> None:
    with pytest.raises(ValidationError) as e:
        engine.blend([BlendComponent(a, amounts[0], units[0]), BlendComponent(b, amounts[1], units[1])])
    assert e.value.code == code


def test_normalize_and_duplicates(engine, a, b) -> None:
    r = engine.blend([BlendComponent(a, 5, "vol%"), BlendComponent(b, 4, "vol%")], BlendOptions(normalize=True))
    assert r.fractions.volume.sum() == pytest.approx(1.0)
    assert any(i.code == "BLEND.NORMALIZED" for i in r.issues)
    with pytest.raises(ValidationError) as e:
        engine.blend([BlendComponent(a, 50, "vol%"), BlendComponent(a, 50, "vol%")])
    assert e.value.code == "BLEND.DUPLICATE"
    with pytest.raises(ValidationError):
        engine.blend([])


def test_flows_and_mole_units(engine, a, b) -> None:
    r = engine.blend([BlendComponent(a, 100, "m3/h"), BlendComponent(b, 50, "t/h")])
    assert r.fractions.amount_class == "flow"
    assert r.fractions.total_mass == pytest.approx((100 * 800 + 50000) / 3600, rel=1e-9)  # kg/s
    m = engine.blend([BlendComponent(a, 1, "kmol"), BlendComponent(b, 1, "kmol")])
    assert m.fractions.mole == pytest.approx([0.5, 0.5])
    assert m.fractions.mass[0] == pytest.approx(150 / 400)
    assert classify_amount_unit("MMSCFD")[:2] == ("flow", "mole")
    with pytest.raises(ValidationError):
        classify_amount_unit("kg/m3")
    with pytest.raises(ValidationError):
        classify_amount_unit("kg/s2")
    with pytest.raises(ValidationError):
        classify_amount_unit("mgKOH/g")


def test_gas_blends(engine, make_material) -> None:
    ch4 = make_material("ch4", [("molecular_weight", 16.043, "g/mol"), ("lower_flammability_limit", 4.4, "vol%"),
                                ("hhv", 55.51, "MJ/kg")], phase=Phase.GAS, category=MaterialCategory.GAS)
    h2 = make_material("h2", [("molecular_weight", 2.016, "g/mol"), ("lower_flammability_limit", 4.0, "vol%"),
                              ("hhv", 141.79, "MJ/kg")], phase=Phase.GAS, category=MaterialCategory.GAS)
    r = engine.blend([BlendComponent(ch4, 70, "mol%"), BlendComponent(h2, 30, "mol%")])
    assert r.fractions.volume == pytest.approx(r.fractions.mole)  # ideal gas
    assert r.value("lower_flammability_limit") == pytest.approx(1 / (0.7 / 4.4 + 0.3 / 4.0))
    w = np.array([0.7 * 16.043, 0.3 * 2.016]) / (0.7 * 16.043 + 0.3 * 2.016)
    assert r.value("hhv") == pytest.approx(w @ [55.51, 141.79])
    vol = engine.blend([BlendComponent(ch4, 70, "vol%"), BlendComponent(h2, 30, "vol%")])
    assert vol.fractions.mole == pytest.approx([0.7, 0.3])
    with pytest.raises(ValidationError) as e:
        engine.blend([BlendComponent(ch4, 70, "m3"), BlendComponent(h2, 30, "m3")])
    assert e.value.code == "BLEND.GAS_VOLUME"
    std = engine.blend([BlendComponent(ch4, 70, "Nm3"), BlendComponent(h2, 30, "Nm3")])
    assert std.fractions.mole == pytest.approx([0.7, 0.3])


def test_conversion_data_missing(engine, make_material) -> None:
    x = make_material("x", [("sulfur", 1.0, "wt%")])
    y = make_material("y", [("sulfur", 2.0, "wt%"), ("density", 900, "kg/m3", {"temperature": 15})])
    with pytest.raises(ValidationError) as e:
        engine.blend([BlendComponent(x, 50, "vol%"), BlendComponent(y, 50, "vol%")])
    assert e.value.code == "BLEND.CONVERSION_DATA"
    r = engine.blend([BlendComponent(x, 50, "wt%"), BlendComponent(y, 50, "wt%")])
    assert r.fractions.volume is None and r.value("sulfur") == pytest.approx(1.5)
    assert r.get("density", 288.15).status == "error"  # volume basis unavailable


def test_distillation_blending_and_derived(engine, make_material) -> None:
    d1 = DistillationCurve.from_points("D86", [(0, 180), (10, 210), (50, 270), (90, 340), (95, 350), (100, 360)])
    d2 = DistillationCurve.from_points("D86", [(0, 150), (10, 170), (50, 200), (90, 240), (95, 250), (100, 265)])
    x = make_material("x", [("density", 840, "kg/m3", {"temperature": 15})], [d1])
    y = make_material("y", [("density", 800, "kg/m3", {"temperature": 15})], [d2])
    r = engine.blend([BlendComponent(x, 70, "vol%"), BlendComponent(y, 30, "vol%")])
    assert r.tbp is not None and r.d86 is not None
    t10, t50, t90 = (r.value(k) for k in ("d86_t10", "d86_t50", "d86_t90"))
    assert d2.temperature_at(50) < t50 < d1.temperature_at(50)
    assert r.value("d86_fbp") <= 360 + K + 1e-6  # bounded by the heaviest component end point
    assert r.value("d86_ibp") >= 150 + K - 1e-6
    ci = r.get("cetane_index")
    from apb.correlations.petroleum import cetane_index_d4737a
    assert ci.value == pytest.approx(cetane_index_d4737a(r.value("density", 288.15), t10 - K, t50 - K, t90 - K))
    assert 0 < r.value("e250") < r.value("e350") <= 100
    assert r.get("watson_k").status == "calculated"
    # scalar D86 points are assembled into curves when no curve is given
    s = make_material("s", [("density", 820, "kg/m3", {"temperature": 15}), ("d86_t10", 200, "degC"),
                            ("d86_t50", 250, "degC"), ("d86_t90", 320, "degC")])
    r2 = engine.blend([BlendComponent(s, 50, "vol%"), BlendComponent(y, 50, "vol%")])
    assert r2.d86 is not None
    partial = engine.blend([BlendComponent(x, 50, "vol%"),
                            BlendComponent(make_material("n", [("density", 800, "kg/m3", {"temperature": 15})]), 50,
                                           "vol%")])
    assert any(i.code == "BLEND.DISTILLATION_INCOMPLETE" for i in partial.issues)


def test_shrinkage_and_compatibility(engine, make_material) -> None:
    light = make_material("cond", [("api_gravity", 60.0, "-"), ("solubility_blending_number", 20.0, "-"),
                                   ("insolubility_number", 0.0, "-")])
    heavy = make_material("hvy", [("api_gravity", 20.0, "-"), ("solubility_blending_number", 90.0, "-"),
                                  ("insolubility_number", 40.0, "-")])
    r = engine.blend([BlendComponent(light, 60, "vol%"), BlendComponent(heavy, 40, "vol%")],
                     BlendOptions(apply_shrinkage=True))
    rho = r.get("density", 288.15)
    assert rho.value > rho.calculated_value  # shrinkage increases density (same mass, less volume)
    from apb.correlations.petroleum import shrinkage_api_12_3
    s = shrinkage_api_12_3(r.fractions.volume[0] * 100, 60.0, 20.0)
    assert rho.value == pytest.approx(rho.calculated_value / (1 - s / 100))
    # Wiehe: S_BN(mix) = 0.6*20 + 0.4*90 = 48 > I_N = 40 -> compatible
    assert r.compatibility["s_bn_mix"] == pytest.approx(48.0)
    assert r.compatibility["compatible"] is True
    bad = engine.blend([BlendComponent(light, 80, "vol%"), BlendComponent(heavy, 20, "vol%")])
    assert bad.compatibility["s_bn_mix"] == pytest.approx(34.0)
    assert bad.compatibility["compatible"] is False
    assert any(i.code == "BLEND.INCOMPATIBLE" for i in bad.issues)
    partial = make_material("p", [("api_gravity", 30.0, "-")])
    r3 = engine.blend([BlendComponent(light, 50, "vol%"), BlendComponent(partial, 50, "vol%")])
    assert r3.compatibility["compatible"] is None
    no_asph = engine.blend([BlendComponent(light, 50, "vol%"),
                            BlendComponent(make_material("q", [("api_gravity", 30.0, "-"),
                                                               ("solubility_blending_number", 50.0, "-")]), 50,
                                           "vol%")])
    assert no_asph.compatibility["compatible"] is None


def test_three_component_shrinkage_skipped(engine, a, b, make_material) -> None:
    c = make_material("c", [("density", 870, "kg/m3", {"temperature": 15})])
    r = engine.blend([BlendComponent(a, 30, "vol%"), BlendComponent(b, 30, "vol%"), BlendComponent(c, 40, "vol%")],
                     BlendOptions(apply_shrinkage=True, properties=["density"]))
    assert any(i.code == "BLEND.SHRINKAGE_SKIPPED" for i in r.issues)
