"""Provenance model and property registry."""

from __future__ import annotations

import math

import pytest

from apb.core.errors import APBError, NotFoundError, UnitError, ValidationError, max_severity, warning
from apb.core.provenance import (
    CalculationTrace,
    Conditions,
    Confidence,
    DataQuality,
    PropertyValue,
    Source,
    TraceInput,
    Uncertainty,
    derived_quality,
    weakest_quality,
)
from apb.models.material import Material, PropertySet, make_value
from apb.properties.registry import PropertyDefinition, PropertyGroup, PropertyRegistry


class TestQuality:
    def test_weakest_and_derived(self) -> None:
        assert weakest_quality([]) == DataQuality.ASSUMED
        assert weakest_quality([DataQuality.MEASURED, DataQuality.ESTIMATED]) == DataQuality.ESTIMATED
        assert derived_quality([DataQuality.MEASURED], DataQuality.CALCULATED) == DataQuality.CALCULATED
        assert derived_quality([DataQuality.MEASURED], DataQuality.CORRELATED) == DataQuality.CORRELATED
        assert derived_quality([DataQuality.ASSUMED], DataQuality.CALCULATED) == DataQuality.ASSUMED

    def test_confidence_order(self) -> None:
        assert min(Confidence.HIGH, Confidence.LOW) == Confidence.LOW
        assert Confidence.MEDIUM.label == "medium"


class TestUncertainty:
    def test_interval_and_expanded(self) -> None:
        u = Uncertainty(std=0.5)
        assert u.expanded == 1.0
        assert u.interval(10.0) == (9.0, 11.0)
        assert Uncertainty(low=1.0, high=2.0).interval(1.5) == (1.0, 2.0)
        assert Uncertainty().interval(1.0) is None
        assert Uncertainty().expanded is None

    def test_invalid(self) -> None:
        with pytest.raises(ValueError):
            Uncertainty(std=-1.0)
        with pytest.raises(ValueError):
            Uncertainty(std=math.nan)
        with pytest.raises(ValueError):
            Uncertainty(low=2.0, high=1.0)

    def test_scaled(self) -> None:
        u = Uncertainty(std=1.0, low=1.0, high=3.0).scaled(-2.0, 1.0)
        assert u.std == 2.0 and (u.low, u.high) == (-5.0, -1.0)
        assert "std" in u.to_dict()


class TestPropertyValue:
    def test_non_finite_rejected(self) -> None:
        with pytest.raises(ValueError):
            PropertyValue("density", math.inf, "kg/m3")

    def test_to_dict_contains_provenance(self) -> None:
        pv = PropertyValue("density", 850.0, "kg/m3", DataQuality.MEASURED, Confidence.HIGH, Uncertainty(std=0.5),
                           Source("lab", "LIMS", "ASTM D4052"), Conditions(288.15),
                           trace=CalculationTrace("m", "method", inputs=[TraceInput("x", 1.0)],
                                                  parameters={"f": [1.0, math.nan]}))
        d = pv.to_dict()
        assert d["quality"] == "measured" and d["source"]["method"] == "ASTM D4052"
        assert d["trace"]["parameters"]["f"] == [1.0, None]

    def test_conditions_match(self) -> None:
        assert Conditions(313.15).matches(Conditions(313.15))
        assert not Conditions(313.15).matches(Conditions(None))
        assert not Conditions(313.15).matches(Conditions(373.15))
        assert not Conditions(313.15, 1e5).matches(Conditions(313.15, 2e5))


class TestErrors:
    def test_issue_helpers(self) -> None:
        assert max_severity([]) is None
        assert max_severity([warning("A", "a")]).value == "warning"
        err = APBError("boom", code="X.Y", a=1)
        assert err.to_issue().code == "X.Y" and err.to_issue().context == {"a": 1}


class TestRegistry:
    def test_lookup_by_alias(self, registry) -> None:
        assert registry.resolve("API").id == "api_gravity"
        assert registry.resolve("Sulphur").id == "sulfur"
        assert registry.resolve("KV40").id == "kinematic_viscosity"
        assert registry.resolve("(R+M)/2").id == "aki"
        with pytest.raises(NotFoundError):
            registry.resolve("nonsense property")
        with pytest.raises(NotFoundError):
            registry.get("nonsense")

    def test_catalog_is_complete_and_consistent(self, registry) -> None:
        assert len(registry) > 100
        ids = registry.ids()
        for d in registry:
            assert d.default_rule
            for dep in d.derived_from:
                assert dep in ids or dep == "distillation"
            if d.typical_min is not None and d.hard_min is not None:
                assert d.typical_min >= d.hard_min
            assert d.to_dict()["id"] == d.id
        assert registry.by_group(PropertyGroup.METALS)

    def test_composition_basis(self, registry) -> None:
        arom = registry.get("aromatics")
        assert arom.to_canonical(25, "vol%") == (25.0, "vol%")
        assert arom.to_canonical(0.25, "mass fraction") == (25.0, "wt%")
        assert arom.basis_of_unit("mol%") == "mole"
        with pytest.raises(UnitError) as e:
            arom.to_canonical(25, "%")
        assert e.value.code == "UNIT.BASIS_REQUIRED"

    def test_register_validation(self) -> None:
        reg = PropertyRegistry()
        d = PropertyDefinition("x", "X", PropertyGroup.PHYSICAL, "density", "kg/m3", "linear_volume")
        reg.register(d)
        assert "x" in reg
        with pytest.raises(ValidationError):
            reg.register(d)
        reg.register(d, replace=True)
        with pytest.raises(ValidationError):
            reg.register(PropertyDefinition("y", "Y", PropertyGroup.PHYSICAL, "nope", "kg", "linear_mass"))


class TestMaterialModel:
    def test_make_value_conversions_and_defaults(self, registry) -> None:
        pv, issues = make_value(registry, "sulfur", 500, "ppmw")
        assert pv.value == pytest.approx(0.05) and pv.unit == "wt%" and pv.entered_unit == "ppmw"
        pv, issues = make_value(registry, "kinematic_viscosity", 3.0, "cSt")
        assert pv.conditions.temperature == pytest.approx(313.15)
        assert [i.code for i in issues] == ["PROPERTY.DEFAULT_TEMPERATURE"]
        pv, _ = make_value(registry, "flash_point", 60, "degC", uncertainty=2, uncertainty_unit="degC")
        assert pv.value == pytest.approx(333.15) and pv.uncertainty.std == pytest.approx(2.0)
        pv, _ = make_value(registry, "density", 850, "kg/m3", uncertainty=0.001, uncertainty_is_relative=True,
                           temperature=20, temperature_unit="degC", pressure=1, pressure_unit="atm",
                           quality="estimated", confidence="medium")
        assert pv.uncertainty.std == pytest.approx(0.85) and pv.conditions.pressure == pytest.approx(101325.0)
        assert pv.confidence == Confidence.MEDIUM

    def test_make_value_rejects_non_physical(self, registry) -> None:
        with pytest.raises(ValidationError) as e:
            make_value(registry, "density", -5, "kg/m3")
        assert e.value.code == "PROPERTY.NON_PHYSICAL"
        with pytest.raises(ValidationError):
            make_value(registry, "density", 850, "kg/m3", uncertainty=-1)

    def test_property_set_preference(self, registry) -> None:
        ps = PropertySet()
        est, _ = make_value(registry, "density", 840, "kg/m3", quality="estimated", temperature=15,
                            temperature_unit="degC")
        meas, _ = make_value(registry, "density", 835, "kg/m3", temperature=15, temperature_unit="degC")
        ps.add(est)
        ps.add(meas)
        assert ps.value("density") == 835  # measured preferred
        again, _ = make_value(registry, "density", 836, "kg/m3", temperature=15, temperature_unit="degC")
        ps.add(again)  # same conditions & quality -> replaces
        assert len(ps.all("density")) == 2 and ps.value("density", 288.15) == 836
        assert ps.best("density", 300.0) is None
        ps.remove("density")
        assert not ps.has("density") and len(ps) == 0

    def test_material_ids(self) -> None:
        with pytest.raises(ValidationError):
            Material("bad id!", "x")
        with pytest.raises(ValidationError):
            Material("ok", "")
