"""Unit parsing and conversion: exact definitions, conventions and error handling."""

from __future__ import annotations

import pytest

from apb.core.errors import UnitError
from apb.core.units import (
    DIMENSIONS,
    check_dimension,
    convert,
    convert_difference,
    dimension_of,
    from_si,
    is_compatible,
    parse_unit,
    to_si,
)


@pytest.mark.parametrize("value,src,dst,expected", [
    (100.0, "degC", "degF", 212.0),
    (0.0, "degC", "K", 273.15),
    (32.0, "degF", "degC", 0.0),
    (491.67, "degR", "K", 273.15),
    (1.0, "bbl", "L", 158.987294928),
    (1.0, "bbl", "USgal", 42.0),
    (1.0, "psi", "kPa", 6.894757293168361),
    (1.0, "atm", "bar", 1.01325),
    (760.0, "torr", "kPa", 101.325),
    (1.0, "mmHg", "Pa", 133.322387415),
    (0.0, "barg", "bar", 1.01325),
    (0.0, "psig", "psia", 14.695948775513449),
    (1.0, "kJ/kg.K", "Btu/(lb*degF)", 0.2388458966274959),
    (1.0, "W/m K", "Btu/(h*ft*degF)", 0.5777893165429983),
    (1.0, "Btu/lb", "kJ/kg", 2.326),
    (1.0, "cSt", "m2/s", 1e-6),
    (1.0, "cP", "Pa*s", 1e-3),
    (1.0, "g/cm3", "kg/m3", 1000.0),
    (1.0, "PTB", "mg/L", 2.853010174211824),
    (1.0, "mg/100mL", "kg/m3", 0.01),
    (10.0, "ppmw", "wt%", 0.001),
    (1.0, "mass fraction", "wt%", 100.0),
    (1.0, "mol/mol", "mol%", 100.0),
    (1.0, "ppmv", "vol%", 1e-4),
    (1.0, "t/h", "kg/s", 1000.0 / 3600.0),
    (1.0, "kbbl/d", "m3/h", 158.987294928 / 24.0),
    (1.0, "kmol/h", "mol/s", 1000.0 / 3600.0),
    (1.0, "MMSCFD", "kmol/h", 49.803796091643584),
    (8.314462618 * 273.15 / 101.325, "Nm3", "kmol", 1.0),
    (1.0, "kcal", "kJ", 4.184),
    (1.0, "MMBtu", "GJ", 1.05505585262),
    (1.0, "mN/m", "dyn/cm", 1.0),
    (1.0, "lb/lbmol", "g/mol", 1.0),
    (1.0, "1/h", "1/s", 1.0 / 3600.0),
])
def test_exact_conversions(value: float, src: str, dst: str, expected: float) -> None:
    assert convert(value, src, dst) == pytest.approx(expected, rel=1e-12)


def test_temperature_offsets_and_differences() -> None:
    assert convert(-40.0, "degC", "degF") == pytest.approx(-40.0)
    assert convert_difference(2.0, "degC", "degF") == pytest.approx(3.6)
    assert convert_difference(1.0, "K", "degC") == pytest.approx(1.0)
    # inside a compound unit a temperature is a difference: no offset
    assert parse_unit("J/(g*degC)").offset == 0.0
    assert to_si(25.0, "degC") == pytest.approx(298.15)
    assert from_si(298.15, "degC") == pytest.approx(25.0)


def test_denominator_convention() -> None:
    # everything after "/" up to the next "/" is in the denominator
    assert parse_unit("kJ/kg.K").factor == pytest.approx(parse_unit("kJ/(kg*K)").factor)
    assert parse_unit("W/m K").dim == parse_unit("W/(m*K)").dim
    assert parse_unit("m/s/s").dim == parse_unit("m/s^2").dim


def test_exponents_and_attached_digits() -> None:
    assert parse_unit("m3").dim == (3, 0, 0, 0, 0, 0)
    assert parse_unit("m^-1").dim == (-1, 0, 0, 0, 0, 0)
    assert parse_unit("m**2").dim == (2, 0, 0, 0, 0, 0)
    assert parse_unit("mm²/s").factor == pytest.approx(1e-6)
    assert parse_unit("Nm3/h").dim == (0, 0, -1, 0, 1, 0)  # Nm3 is an amount, not Nm^3
    assert parse_unit("").factor == 1.0


def test_basis_kinds_are_not_interchangeable() -> None:
    with pytest.raises(UnitError) as e:
        convert(1.0, "wt%", "vol%")
    assert e.value.code == "UNIT.MISMATCH"
    with pytest.raises(UnitError):
        convert(1.0, "mol%", "wt%")
    assert not is_compatible("wt%", "%")
    assert is_compatible("ppmw", "wt%")


@pytest.mark.parametrize("bad,code", [("ppm", "UNIT.AMBIGUOUS"), ("ppb", "UNIT.AMBIGUOUS"),
                                      ("fraction", "UNIT.AMBIGUOUS")])
def test_ambiguous_units_rejected(bad: str, code: str) -> None:
    with pytest.raises(UnitError) as e:
        parse_unit(bad)
    assert e.value.code == code


@pytest.mark.parametrize("bad", ["furlong", "kg/(m", "kg)", "m^x", "m^1.5", "#", "kg/", "x" * 70, "wt%^2",
                                 "kg/wt%", "wt%*m"])
def test_malformed_or_unknown_units(bad: str) -> None:
    with pytest.raises(UnitError):
        parse_unit(bad)


def test_parse_unit_type_check() -> None:
    with pytest.raises(UnitError):
        parse_unit(5)  # type: ignore[arg-type]


def test_dimension_mismatch() -> None:
    with pytest.raises(UnitError):
        convert(1.0, "kg", "m3")
    with pytest.raises(UnitError):
        check_dimension("kg", "density")
    with pytest.raises(UnitError):
        check_dimension("kg", "no_such_dimension")
    assert check_dimension("lb/ft3", "density").factor > 0


def test_dimension_registry_units_all_parse() -> None:
    for d in DIMENSIONS.values():
        for u in d.units:
            assert parse_unit(u).compatible(d.unit), (d.name, u)
    assert "density" in dimension_of("kg/m3")
    assert "mass_concentration" in dimension_of("kg/m3")


def test_dimension_string() -> None:
    assert parse_unit("J").dimension_string == "m^2*kg*s^-2"
    assert parse_unit("wt%").dimension_string == "1 [mass_fraction]"
    assert parse_unit("m").dimension_string == "m"
