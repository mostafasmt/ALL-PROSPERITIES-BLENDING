"""Chemical formula parsing and molar mass.

Supported syntax
----------------
* elements with integer or decimal counts: ``C7H16``, ``CH1.85S0.01`` (lumped pseudo-species)
* groups: ``Ca(OH)2``, ``[Fe(CN)6]``
* hydrates / adducts: ``CuSO4·5H2O`` or ``CuSO4*5H2O`` (a ``.`` is always a decimal point, so that
  lumped formulas such as ``CH1.85`` are unambiguous)
* charge: ``SO4^2-``, ``Fe^3+``, ``NH4^+``, ``HS-``, ``NH4+``, ``SO4--``
  (use the ``^`` form for multiple charges: ``Fe3+`` would read as Fe₃ with charge +1)
* phase tag: ``H2O(l)``, ``S(s)``, ``CO2(g)``, ``NaCl(aq)``

Atomic weights: IUPAC standard/conventional values (CIAAW 2021, abridged).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apb.core.errors import ValidationError

ATOMIC_WEIGHTS: dict[str, float] = {
    "H": 1.008, "He": 4.0026, "Li": 6.94, "Be": 9.0122, "B": 10.81, "C": 12.011, "N": 14.007, "O": 15.999,
    "F": 18.998, "Ne": 20.180, "Na": 22.990, "Mg": 24.305, "Al": 26.982, "Si": 28.085, "P": 30.974,
    "S": 32.06, "Cl": 35.45, "Ar": 39.95, "K": 39.098, "Ca": 40.078, "Ti": 47.867, "V": 50.942, "Cr": 51.996,
    "Mn": 54.938, "Fe": 55.845, "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zn": 65.38, "As": 74.922,
    "Se": 78.971, "Br": 79.904, "Kr": 83.798, "Mo": 95.95, "Pd": 106.42, "Ag": 107.87, "Sn": 118.71,
    "I": 126.90, "Xe": 131.29, "Ba": 137.33, "La": 138.91, "Ce": 140.12, "W": 183.84, "Pt": 195.08,
    "Hg": 200.59, "Pb": 207.2, "Re": 186.21, "Rh": 102.91, "Ru": 101.07, "Ga": 69.723, "Ge": 72.630,
    "Zr": 91.224, "Nb": 92.906, "Cd": 112.41, "Sb": 121.76, "Te": 127.60, "Cs": 132.91, "Sr": 87.62,
    "Rb": 85.468, "Y": 88.906, "Bi": 208.98, "U": 238.03, "Th": 232.04, "Au": 196.97, "Ir": 192.22,
    "Os": 190.23, "Ta": 180.95, "Hf": 178.49, "In": 114.82, "Tl": 204.38, "Sc": 44.956,
    "D": 2.0141,  # deuterium, for isotopic labelling studies
}

_PHASE_RE = re.compile(r"\((g|l|s|aq|cr)\)$")
_CHARGE_CARET = re.compile(r"\^(\d*)([+-])$|\^([+-])(\d*)$")
_CHARGE_SIGNS = re.compile(r"([+-]+)$")
_CHARGE_SIGN_NUM = re.compile(r"([+-])(\d+)$")
_TOKEN = re.compile(r"([A-Z][a-z]?)|(\d+(?:\.\d+)?)|([(\[])|([)\]])")


@dataclass(frozen=True)
class ParsedFormula:
    formula: str
    elements: dict[str, float]
    charge: int
    phase: str | None

    @property
    def molar_mass(self) -> float:
        return molar_mass(self.elements)


def _split_charge(s: str) -> tuple[str, int]:
    m = _CHARGE_CARET.search(s)
    if m:
        if m.group(2):
            mag, sign = m.group(1), m.group(2)
        else:
            sign, mag = m.group(3), m.group(4)
        z = int(mag) if mag else 1
        return s[: m.start()], z if sign == "+" else -z
    m = _CHARGE_SIGN_NUM.search(s)
    if m and m.start() > 0 and not s[m.start() - 1].isdigit():
        z = int(m.group(2))
        return s[: m.start()], z if m.group(1) == "+" else -z
    m = _CHARGE_SIGNS.search(s)
    if m:
        signs = m.group(1)
        if len(set(signs)) > 1:
            raise ValidationError(f"mixed charge signs in '{s}'")
        return s[: m.start()], len(signs) if signs[0] == "+" else -len(signs)
    return s, 0


def _parse_body(s: str, full: str) -> dict[str, float]:
    tokens = []
    pos = 0
    while pos < len(s):
        m = _TOKEN.match(s, pos)
        if not m:
            raise ValidationError(f"invalid character {s[pos]!r} in formula '{full}'")
        tokens.append(m.groups())
        pos = m.end()

    def count_at(i: int) -> tuple[float, int]:
        if i < len(tokens) and tokens[i][1]:
            n = float(tokens[i][1])
            if n <= 0:
                raise ValidationError(f"non-positive count in formula '{full}'")
            return n, i + 1
        return 1.0, i

    stack: list[dict[str, float]] = [{}]
    i = 0
    while i < len(tokens):
        el, num, op, _cl = tokens[i]
        if el:
            if el not in ATOMIC_WEIGHTS:
                raise ValidationError(f"unknown element '{el}' in formula '{full}'")
            n, i = count_at(i + 1)
            stack[-1][el] = stack[-1].get(el, 0.0) + n
        elif num:
            raise ValidationError(f"misplaced number in formula '{full}'")
        elif op:
            stack.append({})
            i += 1
        else:
            if len(stack) == 1:
                raise ValidationError(f"unbalanced bracket in formula '{full}'")
            group = stack.pop()
            n, i = count_at(i + 1)
            for k, v in group.items():
                stack[-1][k] = stack[-1].get(k, 0.0) + v * n
    if len(stack) != 1:
        raise ValidationError(f"unbalanced bracket in formula '{full}'")
    return stack[0]


def parse_formula(formula: str) -> ParsedFormula:
    if not isinstance(formula, str) or not formula.strip():
        raise ValidationError("empty formula")
    s = formula.strip().replace(" ", "")
    if len(s) > 200:
        raise ValidationError("formula too long")
    phase = None
    m = _PHASE_RE.search(s)
    if m:
        phase = m.group(1)
        s = s[: m.start()]
    s, charge = _split_charge(s)
    elements: dict[str, float] = {}
    for idx, part in enumerate(re.split(r"[·•*]", s)):
        if not part:
            continue
        mult = 1.0
        mm = re.match(r"^(\d+(?:\.\d+)?)(?=[A-Z(\[])", part)
        if mm:
            if idx == 0:
                raise ValidationError(f"leading coefficient in formula '{formula}': write coefficients in the "
                                      "reaction equation, not in the species formula")
            mult = float(mm.group(1))
            part = part[mm.end():]
        for k, v in _parse_body(part, formula).items():
            elements[k] = elements.get(k, 0.0) + v * mult
    if not elements:
        raise ValidationError(f"no elements in formula '{formula}'")
    return ParsedFormula(formula, {k: v for k, v in elements.items() if v != 0}, charge, phase)


def molar_mass(elements: dict[str, float]) -> float:
    return sum(ATOMIC_WEIGHTS[e] * n for e, n in elements.items())
