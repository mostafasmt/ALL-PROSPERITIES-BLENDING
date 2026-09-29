"""Safety-critical validation functions (target: 100 % line and branch coverage)."""

from __future__ import annotations

import math

import pytest

from apb.core.errors import Issue, Severity
from apb.core.validation import (
    balance_closure,
    check_balance,
    check_element_balance,
    check_finite,
    check_flow,
    check_fractions,
    check_monotonic,
    check_property_consistency,
    check_property_value,
    check_yields,
    has_blocking,
    is_finite_number,
    worst,
)

K = 273.15


def codes(issues: list[Issue]) -> list[str]:
    return [i.code for i in issues]


class TestPrimitives:
    @pytest.mark.parametrize("value,ok", [(1.0, True), (0, True), (-3, True), (math.nan, False), (math.inf, False),
                                          ("1", False), (None, False), (True, False)])
    def test_is_finite_number(self, value: object, ok: bool) -> None:
        assert is_finite_number(value) is ok

    def test_check_finite(self) -> None:
        assert check_finite("x", 2.0) == []
        (i,) = check_finite("x", math.nan)
        assert i.code == "VALUE.NOT_FINITE" and i.severity == Severity.CRITICAL

    def test_check_flow(self) -> None:
        assert check_flow("f", 0.0) == []
        assert codes(check_flow("f", -1.0)) == ["FLOW.NEGATIVE"]
        assert codes(check_flow("f", math.inf)) == ["VALUE.NOT_FINITE"]


class TestPropertyValue:
    def test_physical_typical_and_atypical(self, registry) -> None:
        d = registry.get("density")
        assert check_property_value(d, 850.0) == []
        (i,) = check_property_value(d, 5000.0)
        assert i.code == "PROPERTY.ATYPICAL" and i.severity == Severity.WARNING
        (i,) = check_property_value(d, -1.0)
        assert i.code == "PROPERTY.NON_PHYSICAL" and i.severity == Severity.ERROR
        (i,) = check_property_value(d, 0.0)  # exclusive minimum
        assert i.code == "PROPERTY.NON_PHYSICAL"
        assert codes(check_property_value(d, math.nan)) == ["VALUE.NOT_FINITE"]

    def test_hard_max(self, registry) -> None:
        (i,) = check_property_value(registry.get("sulfur"), 101.0, label="S")
        assert i.code == "PROPERTY.NON_PHYSICAL"


class TestFractions:
    def test_valid(self) -> None:
        assert check_fractions([0.25, 0.75]) == []
        assert check_fractions([25, 75], expected_sum=100.0) == []

    def test_empty(self) -> None:
        assert codes(check_fractions([])) == ["FRACTIONS.EMPTY"]

    def test_negative_and_nan(self) -> None:
        assert codes(check_fractions([1.2, -0.2])) == ["FRACTIONS.NEGATIVE"]
        assert codes(check_fractions([math.nan, 1.0])) == ["FRACTIONS.NOT_FINITE"]

    def test_sum(self) -> None:
        (i,) = check_fractions([0.5, 0.4])
        assert i.code == "FRACTIONS.SUM" and i.context["total"] == pytest.approx(0.9)


class TestYields:
    def test_ok_and_closed(self) -> None:
        assert check_yields([30, 70], must_close=True) == []
        assert check_yields([30, 60]) == []

    def test_not_closed(self) -> None:
        assert codes(check_yields([30, 60], must_close=True)) == ["YIELD.NOT_CLOSED"]

    def test_out_of_range(self) -> None:
        assert codes(check_yields([120.0])) == ["YIELD.OUT_OF_RANGE"]
        assert codes(check_yields([-5.0])) == ["YIELD.OUT_OF_RANGE"]
        assert codes(check_yields([math.nan])) == ["YIELD.NOT_FINITE"]

    def test_sum_exceeds(self) -> None:
        assert codes(check_yields([60, 60])) == ["YIELD.SUM_EXCEEDS"]


class TestBalances:
    def test_closure(self) -> None:
        assert balance_closure(0.0, 5.0) is None
        assert balance_closure(100.0, 99.0) == pytest.approx(99.0)

    def test_check_balance(self) -> None:
        assert check_balance("mass", 100.0, 99.8) == []
        (i,) = check_balance("mass", 100.0, 98.0)
        assert i.code == "BALANCE.NOT_CLOSED" and i.context["imbalance"] == pytest.approx(2.0)
        assert codes(check_balance("mass", math.nan, 1.0)) == ["VALUE.NOT_FINITE"]
        # zero inflow: closure reported as n/a
        (i,) = check_balance("mass", 0.0, 1.0)
        assert "n/a" in i.message

    def test_element_balance(self) -> None:
        assert check_element_balance({"C": 1.0, "H": 4.0}, {"C": 1.0, "H": 4.0}) == []
        (i,) = check_element_balance({"C": 1.0}, {"C": 1.1})
        assert i.code == "BALANCE.ELEMENT" and i.severity == Severity.CRITICAL
        (i,) = check_element_balance({}, {"S": 0.5})
        assert i.context["element"] == "S"

    def test_monotonic(self) -> None:
        assert check_monotonic([1, 2, 2, 3], label="t") == []
        assert codes(check_monotonic([1, 2, 2], label="t", strict=True)) == ["DATA.NOT_MONOTONIC"]
        assert codes(check_monotonic([3, 2], label="t")) == ["DATA.NOT_MONOTONIC"]


class TestConsistency:
    def test_clean_material(self) -> None:
        props = {"flash_point": 60 + K, "fire_point": 70 + K, "autoignition_temperature": 250 + K,
                 "d86_fbp": 360 + K, "pour_point": -12 + K, "cloud_point": -5 + K, "hhv": 45.5, "lhv": 42.8,
                 "ron": 95.0, "mon": 85.0, "density": 835.0, "specific_gravity": 835.0 / 999.016,
                 "api_gravity": 141.5 / (835.0 / 999.016) - 131.5, "carbon": 86.5, "hydrogen": 13.4,
                 "saturates": 60, "sara_aromatics": 30, "resins": 7, "asphaltenes": 3, "paraffins": 40,
                 "olefins": 10, "naphthenes": 20, "aromatics": 30, "d86_ibp": 180 + K, "d86_t10": 210 + K,
                 "d86_t50": 270 + K, "d86_t90": 340 + K, "d86_t95": 350 + K, "e70": 20, "e100": 50, "e150": 80,
                 "lower_flammability_limit": 1.0, "upper_flammability_limit": 6.0, "normal_boiling_point": None}
        assert check_property_consistency(props) == []

    @pytest.mark.parametrize("props,code", [
        ({"flash_point": 300 + K, "autoignition_temperature": 250 + K}, "CONSISTENCY.FLASH_AIT"),
        ({"flash_point": 60 + K, "fire_point": 50 + K}, "CONSISTENCY.FIRE_FLASH"),
        ({"flash_point": 400 + K, "d86_fbp": 360 + K}, "CONSISTENCY.FLASH_FBP"),
        ({"flash_point": 90 + K, "normal_boiling_point": 80 + K}, "CONSISTENCY.FLASH_TB"),
        ({"pour_point": 10 + K, "cloud_point": 0 + K}, "CONSISTENCY.POUR_CLOUD"),
        ({"lower_flammability_limit": 8.0, "upper_flammability_limit": 5.0}, "CONSISTENCY.LFL_UFL"),
        ({"hhv": 40.0, "lhv": 42.0}, "CONSISTENCY.LHV_HHV"),
        ({"ron": 85.0, "mon": 90.0}, "CONSISTENCY.MON_RON"),
        ({"density": 900.0, "specific_gravity": 0.85}, "CONSISTENCY.DENSITY_SG"),
        ({"specific_gravity": 0.85, "api_gravity": 30.0}, "CONSISTENCY.API_SG"),
        ({"carbon": 90.0, "hydrogen": 14.0}, "CONSISTENCY.ELEMENT_SUM"),
        ({"saturates": 60.0, "sara_aromatics": 30.0, "resins": 10.0, "asphaltenes": 10.0}, "CONSISTENCY.SARA_SUM"),
        ({"paraffins": 60.0, "aromatics": 50.0}, "CONSISTENCY.PONA_SUM"),
        ({"d86_t10": 300 + K, "d86_t50": 250 + K}, "CONSISTENCY.D86_ORDER"),
        ({"e70": 40.0, "e100": 30.0}, "CONSISTENCY.EVAP_ORDER"),
    ])
    def test_each_inconsistency_detected(self, props: dict, code: str) -> None:
        assert code in codes(check_property_consistency(props))

    def test_non_finite_values_ignored(self) -> None:
        assert check_property_consistency({"flash_point": math.nan, "autoignition_temperature": 300.0}) == []


class TestSeverityHelpers:
    def test_worst_and_blocking(self) -> None:
        assert worst([]) is None
        issues = check_flow("f", -1) + check_property_consistency({"ron": 85.0, "mon": 90.0})
        assert worst(issues) == Severity.CRITICAL
        assert has_blocking(issues)
        assert not has_blocking(check_property_consistency({"ron": 85.0, "mon": 90.0}))
