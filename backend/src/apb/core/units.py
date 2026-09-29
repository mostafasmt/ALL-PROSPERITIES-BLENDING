"""Rigorous engineering unit handling.

Design goals
------------
* **Dimensional safety** - every unit carries an SI dimension vector
  ``(L, M, T, Θ, N, I)``. Conversions between incompatible dimensions raise
  :class:`~apb.core.errors.UnitError`.
* **Composition-basis safety** - mass, volume and mole fractions are all
  dimensionless in SI, but they are *not* interchangeable. Each fraction unit
  carries a ``kind`` (``mass_fraction``, ``volume_fraction``,
  ``mole_fraction``) and conversions across kinds are refused. Converting
  wt% to vol% needs densities and must be done explicitly by the caller.
* **Offsets** - temperature scales (°C, °F) and gauge pressures (barg, psig)
  have offsets. Offsets apply only to a bare unit with exponent 1; inside a
  compound unit (e.g. ``kJ/(kg*degC)``) the unit denotes a *difference* and
  only the scale factor is used, as in standard metrology practice.
* **Transparent conventions** - in compound expressions everything after a
  ``/`` up to the next ``/`` belongs to the denominator, matching common
  engineering notation: ``kJ/kg.K`` == ``kJ/(kg*K)``, ``W/m K`` == ``W/(m*K)``.
  ``a/b/c`` == ``a/(b*c)``.

Exact definitions used (all conversion factors are exact by definition unless noted):

* 1 lb = 0.45359237 kg; 1 ft = 0.3048 m; 1 in = 0.0254 m
* 1 US gal = 231 in³ = 3.785411784 L; 1 bbl (US oil barrel) = 42 US gal = 158.987294928 L
* 1 atm = 101325 Pa; 1 psi = 6894.757293168361 Pa (lbf/in²); 1 mmHg = 133.322387415 Pa
* 1 cal (thermochemical) = 4.184 J; 1 Btu (IT) = 1055.05585262 J
* standard gas volumes use the ideal gas law with R = 8.314462618 J/(mol·K):
  Nm³ at 0 °C/101.325 kPa, Sm³ at 15 °C/101.325 kPa, SCF at 60 °F/14.696 psia
* 1 yr = 8760 h (365 d); refinery "stream day" vs "calendar day" is a
  modelling choice the user must make explicitly.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from apb.core.errors import UnitError

Dim = tuple[int, int, int, int, int, int]  # L, M, T, Θ, N, I
_ZERO: Dim = (0, 0, 0, 0, 0, 0)
_DIM_NAMES = ("m", "kg", "s", "K", "mol", "A")

R_GAS = 8.314462618  # J/(mol K), exact (2019 SI)
P_ATM = 101325.0
_LB = 0.45359237
_FT = 0.3048
_IN = 0.0254
_GAL = 3.785411784e-3
_BBL = 42 * _GAL  # 0.158987294928 m3
_PSI = _LB * 9.80665 / _IN**2  # 6894.757293168361 Pa
_BTU = 1055.05585262


def _dim(L: int = 0, M: int = 0, T: int = 0, Th: int = 0, N: int = 0, I: int = 0) -> Dim:
    return (L, M, T, Th, N, I)


@dataclass(frozen=True)
class Unit:
    """A (possibly compound) unit.

    ``value_SI = value * factor + offset`` for a bare unit.
    """

    symbol: str
    factor: float
    dim: Dim
    offset: float = 0.0
    kind: str | None = None

    def __mul__(self, other: Unit) -> Unit:
        kind = _combine_kind(self, other, "*")
        return Unit(f"{self.symbol}*{other.symbol}", self.factor * other.factor,
                    tuple(a + b for a, b in zip(self.dim, other.dim, strict=True)), 0.0, kind)  # type: ignore[arg-type]

    def __truediv__(self, other: Unit) -> Unit:
        kind = _combine_kind(self, other, "/")
        return Unit(f"{self.symbol}/{other.symbol}", self.factor / other.factor,
                    tuple(a - b for a, b in zip(self.dim, other.dim, strict=True)), 0.0, kind)  # type: ignore[arg-type]

    def __pow__(self, n: int) -> Unit:
        if self.kind is not None and n != 1:
            raise UnitError(f"cannot raise basis-specific unit '{self.symbol}' to a power")
        return Unit(f"{self.symbol}^{n}", self.factor**n, tuple(a * n for a in self.dim), 0.0, self.kind)  # type: ignore[arg-type]

    def as_difference(self) -> Unit:
        return Unit(self.symbol, self.factor, self.dim, 0.0, self.kind)

    def compatible(self, other: Unit) -> bool:
        return self.dim == other.dim and self.kind == other.kind

    @property
    def dimension_string(self) -> str:
        parts = []
        for name, exp in zip(_DIM_NAMES, self.dim, strict=True):
            if exp == 1:
                parts.append(name)
            elif exp != 0:
                parts.append(f"{name}^{exp}")
        base = "*".join(parts) or "1"
        return f"{base} [{self.kind}]" if self.kind else base


def _combine_kind(a: Unit, b: Unit, op: str) -> str | None:
    # A basis-specific fraction may only be combined with plain scalars.
    if a.kind and b.kind:
        raise UnitError(f"cannot combine basis-specific units '{a.symbol}' {op} '{b.symbol}'")
    if b.kind and op == "/":
        raise UnitError(f"basis-specific unit '{b.symbol}' cannot appear in a denominator")
    kind = a.kind or b.kind
    if kind and (a.dim != _ZERO or b.dim != _ZERO):
        raise UnitError("basis-specific fraction cannot be combined with dimensional unit "
                        f"({a.symbol} {op} {b.symbol})")
    return kind


def _u(symbol: str, factor: float, dim: Dim = _ZERO, offset: float = 0.0, kind: str | None = None) -> Unit:
    return Unit(symbol, factor, dim, offset, kind)


# --------------------------------------------------------------------------------------------
# Atomic units (usable inside compound expressions)
# --------------------------------------------------------------------------------------------
L_, M_, T_, TH_, N_ = _dim(L=1), _dim(M=1), _dim(T=1), _dim(Th=1), _dim(N=1)
_PRESSURE = _dim(L=-1, M=1, T=-2)
_ENERGY = _dim(L=2, M=1, T=-2)
_POWER = _dim(L=2, M=1, T=-3)
_FORCE = _dim(L=1, M=1, T=-2)
_VOLUME = _dim(L=3)

_n_std_nm3 = P_ATM / (R_GAS * 273.15)  # mol per normal m3
_n_std_sm3 = P_ATM / (R_GAS * 288.15)  # mol per standard m3 (15 degC)
_n_std_scf = (14.696 * _PSI) * _FT**3 / (R_GAS * (60.0 + 459.67) * 5.0 / 9.0)  # mol per SCF (60 degF, 14.696 psia)

_ATOMIC: dict[str, Unit] = {}


def _reg(names: tuple[str, ...] | str, factor: float, dim: Dim = _ZERO, offset: float = 0.0,
         kind: str | None = None) -> None:
    if isinstance(names, str):
        names = (names,)
    for n in names:
        _ATOMIC[n] = _u(names[0], factor, dim, offset, kind)


# length
_reg("m", 1.0, L_)
_reg("km", 1e3, L_)
_reg("cm", 1e-2, L_)
_reg("mm", 1e-3, L_)
_reg("dmm", 1e-4, L_)  # decimillimetre (0.1 mm): bitumen penetration
_reg(("um", "µm"), 1e-6, L_)
_reg("in", _IN, L_)
_reg("ft", _FT, L_)
# mass
_reg("kg", 1.0, M_)
_reg("g", 1e-3, M_)
_reg("mg", 1e-6, M_)
_reg(("ug", "µg"), 1e-9, M_)
_reg(("t", "tonne"), 1e3, M_)
_reg("kt", 1e6, M_)
_reg("lb", _LB, M_)
_reg("klb", 1e3 * _LB, M_)
# time
_reg("s", 1.0, T_)
_reg("min", 60.0, T_)
_reg(("h", "hr"), 3600.0, T_)
_reg(("d", "day"), 86400.0, T_)
_reg(("yr", "y", "a"), 8760 * 3600.0, T_)
# temperature (offset applies only when bare)
_reg("K", 1.0, TH_)
_reg(("degC", "°C", "celsius"), 1.0, TH_, 273.15)
_reg(("degF", "°F", "fahrenheit"), 5.0 / 9.0, TH_, 273.15 - 32.0 * 5.0 / 9.0)
_reg(("degR", "°R", "rankine"), 5.0 / 9.0, TH_)
# amount
_reg("mol", 1.0, N_)
_reg("kmol", 1e3, N_)
_reg("mmol", 1e-3, N_)
_reg("lbmol", 1e3 * _LB, N_)
_reg("Nm3", _n_std_nm3, N_)
_reg("Sm3", _n_std_sm3, N_)
_reg("SCF", _n_std_scf, N_)
_reg("MSCF", 1e3 * _n_std_scf, N_)
_reg("MMSCF", 1e6 * _n_std_scf, N_)
# volume
_reg(("L", "l"), 1e-3, _VOLUME)
_reg(("mL", "ml", "cc"), 1e-6, _VOLUME)
_reg("dm3", 1e-3, _VOLUME)
_reg("cm3", 1e-6, _VOLUME)  # overrides cm^3 parse; identical value
_reg("bbl", _BBL, _VOLUME)
_reg("kbbl", 1e3 * _BBL, _VOLUME)
_reg(("gal", "USgal"), _GAL, _VOLUME)
_reg("ft3", _FT**3, _VOLUME)
# pressure
_reg("Pa", 1.0, _PRESSURE)
_reg("kPa", 1e3, _PRESSURE)
_reg("MPa", 1e6, _PRESSURE)
_reg("bar", 1e5, _PRESSURE)
_reg("mbar", 1e2, _PRESSURE)
_reg("atm", P_ATM, _PRESSURE)
_reg(("psi", "psia"), _PSI, _PRESSURE)
_reg("psig", _PSI, _PRESSURE, P_ATM)
_reg("barg", 1e5, _PRESSURE, P_ATM)
_reg("kPag", 1e3, _PRESSURE, P_ATM)
_reg("mmHg", 133.322387415, _PRESSURE)
_reg("torr", P_ATM / 760.0, _PRESSURE)
_reg("inHg", 3386.389, _PRESSURE)  # conventional, 0 degC mercury
_reg(("kgf/cm2", "kg/cm2"), 98066.5, _PRESSURE)
# force / energy / power
_reg("N", 1.0, _FORCE)
_reg("mN", 1e-3, _FORCE)
_reg("dyn", 1e-5, _FORCE)
_reg("J", 1.0, _ENERGY)
_reg("kJ", 1e3, _ENERGY)
_reg("MJ", 1e6, _ENERGY)
_reg("GJ", 1e9, _ENERGY)
_reg("cal", 4.184, _ENERGY)
_reg("kcal", 4184.0, _ENERGY)
_reg("Mcal", 4.184e6, _ENERGY)
_reg("Gcal", 4.184e9, _ENERGY)
_reg(("Btu", "BTU"), _BTU, _ENERGY)
_reg(("MMBtu", "MMBTU"), 1e6 * _BTU, _ENERGY)
_reg("kWh", 3.6e6, _ENERGY)
_reg("MWh", 3.6e9, _ENERGY)
_reg("W", 1.0, _POWER)
_reg("mW", 1e-3, _POWER)
_reg("kW", 1e3, _POWER)
_reg("MW", 1e6, _POWER)
_reg("GW", 1e9, _POWER)
# viscosity
_reg(("cSt", "cst"), 1e-6, _dim(L=2, T=-1))
_reg("St", 1e-4, _dim(L=2, T=-1))
_reg(("cP", "cp"), 1e-3, _dim(L=-1, M=1, T=-1))
_reg("P", 0.1, _dim(L=-1, M=1, T=-1))
# dimensionless helpers (kind None)
_reg(("-", "1", "dimensionless", "unitless"), 1.0)
_reg("%", 0.01)


# --------------------------------------------------------------------------------------------
# Whole-string aliases (checked before the compound parser). Case-insensitive where listed.
# --------------------------------------------------------------------------------------------
MASS_FRACTION = "mass_fraction"
VOLUME_FRACTION = "volume_fraction"
MOLE_FRACTION = "mole_fraction"
ACID_NUMBER = "acid_number"

_ALIASES: dict[str, Unit] = {}


def _alias(names: tuple[str, ...], unit: Unit) -> None:
    for n in names:
        _ALIASES[_norm(n)] = unit


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


_alias(("wt%", "wt %", "%wt", "% wt", "mass%", "mass %", "%mass", "% m/m", "%m/m", "m/m%", "w/w%", "%w/w",
        "w%", "weight%", "wt.%"), _u("wt%", 0.01, kind=MASS_FRACTION))
_alias(("mass fraction", "wt frac", "wtfrac", "kg/kg", "g/g", "w/w", "fraction (mass)"),
       _u("kg/kg", 1.0, kind=MASS_FRACTION))
_alias(("ppmw", "ppm wt", "ppm(w)", "ppmwt", "wppm", "mg/kg", "ppm m/m", "ppm (m/m)"),
       _u("mg/kg", 1e-6, kind=MASS_FRACTION))
_alias(("ppbw", "ppb wt", "ppb(w)", "wppb", "ug/kg", "µg/kg"), _u("µg/kg", 1e-9, kind=MASS_FRACTION))
_alias(("vol%", "vol %", "%vol", "% vol", "v/v%", "%v/v", "% v/v", "lv%", "liquid volume %", "volume%", "v%"),
       _u("vol%", 0.01, kind=VOLUME_FRACTION))
_alias(("volume fraction", "vol frac", "volfrac", "m3/m3", "l/l", "v/v", "fraction (volume)"),
       _u("m3/m3", 1.0, kind=VOLUME_FRACTION))
_alias(("ppmv", "ppm vol", "ppm(v)", "vppm", "ppm v/v"), _u("ppmv", 1e-6, kind=VOLUME_FRACTION))
_alias(("mol%", "mole%", "mol %", "mole %", "%mol", "% mol", "mol/mol%"), _u("mol%", 0.01, kind=MOLE_FRACTION))
_alias(("mole fraction", "mol frac", "molfrac", "mol/mol", "fraction (mole)"),
       _u("mol/mol", 1.0, kind=MOLE_FRACTION))
_alias(("ppm mol", "ppmmol", "ppm(mol)", "molppm", "ppm mol/mol"), _u("ppm mol", 1e-6, kind=MOLE_FRACTION))
_alias(("mgKOH/g", "mg KOH/g", "mg koh/g"), _u("mgKOH/g", 1.0, kind=ACID_NUMBER))
_alias(("ptb", "lb/1000bbl", "lb/1000 bbl", "lb/kbbl"), _u("PTB", _LB / (1000 * _BBL), _dim(L=-3, M=1)))
_alias(("bpd", "bbl/d", "b/d", "bpsd", "bpcd", "bbl/day"), _u("bbl/d", _BBL / 86400.0, _dim(L=3, T=-1)))
_alias(("kbpd", "kbbl/d", "kb/d", "kbpsd"), _u("kbbl/d", 1e3 * _BBL / 86400.0, _dim(L=3, T=-1)))
_alias(("mmscfd", "mmscf/d"), _u("MMSCFD", 1e6 * _n_std_scf / 86400.0, _dim(N=1, T=-1)))
_alias(("cst", "mm2/s", "mm²/s"), _u("mm2/s", 1e-6, _dim(L=2, T=-1)))
_alias(("mpa.s", "mpa*s", "mpas", "mpa s", "mpa·s"), _u("mPa*s", 1e-3, _dim(L=-1, M=1, T=-1)))
_alias(("pa.s", "pa*s", "pas", "pa s", "pa·s"), _u("Pa*s", 1.0, _dim(L=-1, M=1, T=-1)))
_alias(("mg/100ml", "mg/100 ml"), _u("mg/100mL", 1e-6 / 1e-4, _dim(L=-3, M=1)))
_alias(("°c", "degc", "deg c", "celsius"), _ATOMIC["degC"])
_alias(("°f", "degf", "deg f", "fahrenheit"), _ATOMIC["degF"])
_alias(("°r", "degr", "rankine"), _ATOMIC["degR"])
_alias(("", "-", "dimensionless", "unitless", "number", "none"), _ATOMIC["-"])

AMBIGUOUS = {"ppm": "ppm is ambiguous: use ppmw (mg/kg), ppmv or 'ppm mol'",
             "ppb": "ppb is ambiguous: use ppbw or specify the basis",
             "fraction": "'fraction' is ambiguous: use 'mass fraction', 'volume fraction' or 'mole fraction'"}


# --------------------------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------------------------
_TOKEN_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    r"|(?P<name>[A-Za-zµ°Ω%][A-Za-zµ°Ω%_]*)"
    r"|(?P<pow>\*\*|\^)"
    r"|(?P<op>[*/·.()])"
    r"|(?P<ws>\s+)"
    r"|(?P<sign>[-+])"
    r"|(?P<sup>[²³])"
)


@dataclass
class _Tok:
    kind: str
    text: str
    attached: bool  # number directly attached to preceding name (exponent)


def _tokenize(expr: str) -> list[_Tok]:
    toks: list[_Tok] = []
    pos = 0
    prev_kind = None
    while pos < len(expr):
        m = _TOKEN_RE.match(expr, pos)
        if not m:
            raise UnitError(f"invalid character {expr[pos]!r} in unit expression {expr!r}")
        kind = m.lastgroup or ""
        text = m.group()
        pos = m.end()
        if kind == "ws":
            prev_kind = "ws"
            continue
        if kind == "sup":
            toks.append(_Tok("num", "2" if text == "²" else "3", True))
            prev_kind = "num"
            continue
        attached = kind == "num" and prev_kind == "name"
        toks.append(_Tok(kind, text, attached))
        prev_kind = kind
    return toks


class _Parser:
    def __init__(self, expr: str) -> None:
        self.expr = expr
        self.toks = _tokenize(expr)
        self.i = 0

    def peek(self) -> _Tok | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> _Tok:
        t = self.peek()
        if t is None:
            raise UnitError(f"unexpected end of unit expression {self.expr!r}")
        self.i += 1
        return t

    def parse(self) -> Unit:
        if not self.toks:
            return _ATOMIC["-"]
        u = self.quotient()
        if self.peek() is not None:
            raise UnitError(f"unexpected token {self.peek().text!r} in {self.expr!r}")  # type: ignore[union-attr]
        return u

    def quotient(self) -> Unit:
        u = self.product()
        while (t := self.peek()) is not None and t.kind == "op" and t.text == "/":
            self.take()
            u = u / self.product()
        return u

    def product(self) -> Unit:
        u = self.power()
        while (t := self.peek()) is not None:
            if t.kind == "op" and t.text in "*·.":
                self.take()
                u = u * self.power()
            elif t.kind in ("name", "num") or (t.kind == "op" and t.text == "("):
                u = u * self.power()  # juxtaposition / whitespace = multiplication
            else:
                break
        return u

    def power(self) -> Unit:
        base = self.atom()
        t = self.peek()
        if t is not None and t.kind == "num" and t.attached:
            self.take()
            return base ** int(float(t.text))
        if t is not None and t.kind == "pow":
            self.take()
            sign = 1
            s = self.peek()
            if s is not None and s.kind == "sign":
                self.take()
                sign = -1 if s.text == "-" else 1
            n = self.take()
            if n.kind != "num" or float(n.text) != int(float(n.text)):
                raise UnitError(f"exponent must be an integer in {self.expr!r}")
            return base ** (sign * int(float(n.text)))
        return base

    def atom(self) -> Unit:
        t = self.take()
        if t.kind == "op" and t.text == "(":
            u = self.quotient()
            close = self.take()
            if close.text != ")":
                raise UnitError(f"missing ')' in {self.expr!r}")
            return u
        if t.kind == "num":
            return _u(t.text, float(t.text))
        if t.kind == "name":
            nxt = self.peek()
            if nxt is not None and nxt.kind == "num" and nxt.attached and (t.text + nxt.text) in _ATOMIC:
                self.take()  # e.g. "Nm3", "Sm3", "ft3" are atomic units, not Nm^3
                return _ATOMIC[t.text + nxt.text]
            if t.text in _ATOMIC:
                return _ATOMIC[t.text]
            raise UnitError(f"unknown unit {t.text!r} in {self.expr!r}")
        raise UnitError(f"unexpected token {t.text!r} in {self.expr!r}")


@lru_cache(maxsize=4096)
def parse_unit(expr: str) -> Unit:
    """Parse a unit expression into a :class:`Unit`.

    Raises :class:`UnitError` for unknown, ambiguous or malformed units.
    """
    if not isinstance(expr, str):
        raise UnitError(f"unit must be a string, got {type(expr).__name__}")
    s = expr.strip()
    if len(s) > 64:
        raise UnitError("unit expression too long")
    key = _norm(s)
    if key in AMBIGUOUS:
        raise UnitError(AMBIGUOUS[key], code="UNIT.AMBIGUOUS", unit=expr)
    if s in _ATOMIC:
        return _ATOMIC[s]
    if key in _ALIASES:
        return _ALIASES[key]
    unit = _Parser(s).parse()
    return Unit(s, unit.factor, unit.dim, unit.offset, unit.kind)


def _check(src: Unit, dst: Unit) -> None:
    if src.dim != dst.dim or src.kind != dst.kind:
        raise UnitError(
            f"incompatible units: '{src.symbol}' ({src.dimension_string}) -> '{dst.symbol}' ({dst.dimension_string})",
            code="UNIT.MISMATCH", source=src.symbol, target=dst.symbol,
        )


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert an absolute value between units (offsets honoured)."""
    src, dst = parse_unit(from_unit), parse_unit(to_unit)
    _check(src, dst)
    if src.symbol == dst.symbol and src.factor == dst.factor and src.offset == dst.offset:
        return float(value)
    si = float(value) * src.factor + src.offset
    return (si - dst.offset) / dst.factor


def convert_difference(value: float, from_unit: str, to_unit: str) -> float:
    """Convert a difference/uncertainty (offsets ignored), e.g. 2 °C -> 3.6 °F."""
    src, dst = parse_unit(from_unit), parse_unit(to_unit)
    _check(src, dst)
    return float(value) * src.factor / dst.factor


def to_si(value: float, unit: str) -> float:
    u = parse_unit(unit)
    return float(value) * u.factor + u.offset


def from_si(value: float, unit: str) -> float:
    u = parse_unit(unit)
    return (float(value) - u.offset) / u.factor


def is_compatible(a: str, b: str) -> bool:
    try:
        return parse_unit(a).compatible(parse_unit(b))
    except Exception:
        return False


# --------------------------------------------------------------------------------------------
# Named physical dimensions (used by the property registry and the UI unit selectors)
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class DimensionInfo:
    name: str
    reference_unit: str
    units: tuple[str, ...]

    @property
    def unit(self) -> Unit:
        return parse_unit(self.reference_unit)


DIMENSIONS: dict[str, DimensionInfo] = {
    d.name: d
    for d in [
        DimensionInfo("dimensionless", "-", ("-", "%")),
        DimensionInfo("temperature", "K", ("K", "degC", "degF", "degR")),
        DimensionInfo("pressure", "kPa", ("kPa", "Pa", "MPa", "bar", "barg", "psi", "psig", "atm", "mmHg", "torr")),
        DimensionInfo("density", "kg/m3", ("kg/m3", "g/cm3", "g/mL", "kg/L", "lb/ft3", "lb/gal")),
        DimensionInfo("mass_concentration", "mg/L", ("mg/L", "g/m3", "kg/m3", "PTB", "mg/100mL")),
        DimensionInfo("kinematic_viscosity", "mm2/s", ("mm2/s", "cSt", "St", "m2/s")),
        DimensionInfo("dynamic_viscosity", "mPa*s", ("mPa*s", "cP", "Pa*s", "P")),
        DimensionInfo("specific_energy", "MJ/kg", ("MJ/kg", "kJ/kg", "Btu/lb", "kcal/kg")),
        DimensionInfo("volumetric_energy", "MJ/m3", ("MJ/m3", "MJ/L", "Btu/gal", "MMBtu/bbl")),
        DimensionInfo("specific_heat", "kJ/(kg*K)", ("kJ/(kg*K)", "J/(g*K)", "Btu/(lb*degF)", "kcal/(kg*K)")),
        DimensionInfo("molar_energy", "kJ/mol", ("kJ/mol", "J/mol", "kcal/mol", "Btu/lbmol")),
        DimensionInfo("molar_heat_capacity", "J/(mol*K)", ("J/(mol*K)", "kJ/(kmol*K)", "cal/(mol*K)")),
        DimensionInfo("thermal_conductivity", "W/(m*K)", ("W/(m*K)", "mW/(m*K)", "Btu/(h*ft*degF)")),
        DimensionInfo("surface_tension", "mN/m", ("mN/m", "N/m", "dyn/cm")),
        DimensionInfo("molar_mass", "g/mol", ("g/mol", "kg/kmol", "kg/mol", "lb/lbmol")),
        DimensionInfo("mass_fraction", "wt%", ("wt%", "mass fraction", "mg/kg", "µg/kg")),
        DimensionInfo("volume_fraction", "vol%", ("vol%", "volume fraction", "ppmv")),
        DimensionInfo("mole_fraction", "mol%", ("mol%", "mole fraction", "ppm mol")),
        DimensionInfo("acid_number", "mgKOH/g", ("mgKOH/g",)),
        DimensionInfo("mass", "kg", ("kg", "t", "g", "lb", "kt")),
        DimensionInfo("volume", "m3", ("m3", "L", "bbl", "kbbl", "gal", "ft3")),
        DimensionInfo("amount", "kmol", ("kmol", "mol", "lbmol", "Nm3", "Sm3", "SCF", "MMSCF")),
        DimensionInfo("mass_flow", "kg/h", ("kg/h", "t/h", "t/d", "kg/s", "lb/h", "kt/yr")),
        DimensionInfo("volume_flow", "m3/h", ("m3/h", "m3/d", "bbl/d", "kbbl/d", "L/min", "m3/s")),
        DimensionInfo("molar_flow", "kmol/h", ("kmol/h", "mol/s", "Nm3/h", "Sm3/h", "MMSCFD", "lbmol/h")),
        DimensionInfo("energy", "MJ", ("MJ", "kJ", "GJ", "kWh", "MMBtu", "Gcal")),
        DimensionInfo("power", "kW", ("kW", "MW", "W", "MMBtu/h", "Gcal/h", "kcal/h")),
        DimensionInfo("length", "mm", ("mm", "m", "cm", "in", "ft", "dmm")),
        DimensionInfo("time", "h", ("h", "s", "min", "d")),
        DimensionInfo("reciprocal_time", "1/h", ("1/h", "1/s", "1/d")),
        DimensionInfo("molar_volume", "cm3/mol", ("cm3/mol", "m3/kmol", "L/mol")),
        DimensionInfo("specific_surface_area", "m2/g", ("m2/g", "m2/kg")),
        DimensionInfo("specific_volume", "mL/g", ("mL/g", "cm3/g", "m3/kg")),
    ]
}


def dimension_of(unit: str) -> list[str]:
    """Names of all registered dimensions the unit is compatible with."""
    u = parse_unit(unit)
    return [name for name, d in DIMENSIONS.items() if d.unit.compatible(u)]


def check_dimension(unit: str, dimension: str) -> Unit:
    """Parse ``unit`` and verify it belongs to ``dimension``; return the parsed unit."""
    if dimension not in DIMENSIONS:
        raise UnitError(f"unknown dimension {dimension!r}")
    u = parse_unit(unit)
    ref = DIMENSIONS[dimension].unit
    if not ref.compatible(u):
        raise UnitError(
            f"unit '{unit}' ({u.dimension_string}) is not a valid {dimension.replace('_', ' ')} unit "
            f"(expected e.g. {', '.join(DIMENSIONS[dimension].units[:4])})",
            code="UNIT.MISMATCH", unit=unit, dimension=dimension,
        )
    return u


def fmt_temperature_c(kelvin: float) -> float:
    """Convenience: K -> °C."""
    return kelvin - 273.15


def is_finite(x: float) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)
