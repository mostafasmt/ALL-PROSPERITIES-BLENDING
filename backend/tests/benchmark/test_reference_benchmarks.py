"""Benchmarks against independent reference implementations.

* CoolProp high-accuracy (Helmholtz) equations of state - reference vapour pressures and Z.
* The ``chemicals`` library - cross-check of the packaged component database.

These tests document the ACCURACY of the engine's methods; tolerances are the
expected method accuracy, not arbitrary slack. Skipped if the optional
reference packages are not installed.
"""

from __future__ import annotations

import pytest

from apb.thermo.components import default_db
from apb.thermo.eos import CubicEOS

CP = pytest.importorskip("CoolProp.CoolProp")
DB = default_db()

pytestmark = pytest.mark.benchmark

# (database id, CoolProp fluid, T [K], PR tolerance, SRK tolerance) - relative Psat error
PSAT_CASES = [
    ("CH4", "Methane", 150.0, 0.02, 0.02),
    ("C2H6", "Ethane", 250.0, 0.02, 0.02),
    ("C3H8", "Propane", 298.15, 0.02, 0.02),
    ("nC4H10", "n-Butane", 298.15, 0.02, 0.02),
    ("iC4H10", "IsoButane", 298.15, 0.02, 0.02),
    ("nC5H12", "n-Pentane", 320.0, 0.02, 0.02),
    ("nC6H14", "n-Hexane", 298.15, 0.03, 0.03),
    ("nC7H16", "n-Heptane", 350.0, 0.03, 0.03),
    ("C6H6", "Benzene", 298.15, 0.08, 0.03),  # PR over-predicts at low reduced temperature
    ("C7H8", "Toluene", 350.0, 0.05, 0.05),
    ("H2S", "HydrogenSulfide", 250.0, 0.03, 0.03),
    ("CO2", "CarbonDioxide", 250.0, 0.02, 0.02),
    ("H2O", "Water", 373.15, 0.06, 0.10),  # polar: cubic EOS limitation (documented)
]


@pytest.mark.parametrize("cid,fluid,t,tol_pr,tol_srk", PSAT_CASES, ids=[c[0] for c in PSAT_CASES])
def test_vapour_pressure_vs_coolprop(cid, fluid, t, tol_pr, tol_srk) -> None:
    ref = CP.PropsSI("P", "T", t, "Q", 0, fluid)
    comp = DB.get(cid)
    for model, tol in (("PR", tol_pr), ("SRK", tol_srk)):
        p = CubicEOS([comp], model).psat(t)
        assert p == pytest.approx(ref, rel=tol), f"{model} {cid}: {p:.0f} vs {ref:.0f} Pa"


@pytest.mark.parametrize("fluid,cid,t,p", [
    ("Methane", "CH4", 300.0, 10e6),
    ("Nitrogen", "N2", 300.0, 20e6),
    ("CarbonDioxide", "CO2", 350.0, 5e6),
    ("Hydrogen", "H2", 300.0, 10e6),
    ("Ethane", "C2H6", 400.0, 5e6),
])
@pytest.mark.parametrize("model,tol", [("PR", 0.03), ("SRK", 0.025)])
def test_gas_compressibility_vs_coolprop(fluid, cid, t, p, model, tol) -> None:
    """Measured accuracy (see validation report): PR under-predicts dense-gas Z by ~2-3 %, SRK within ~2 %."""
    ref = CP.PropsSI("Z", "T", t, "P", p, fluid)
    z = CubicEOS([DB.get(cid)], model).z(t, p, [1.0])
    assert z == pytest.approx(ref, rel=tol)


@pytest.mark.parametrize("fluid,cid", [("Methane", "CH4"), ("Propane", "C3H8"), ("n-Butane", "nC4H10"),
                                       ("Benzene", "C6H6"), ("Water", "H2O"), ("CarbonDioxide", "CO2"),
                                       ("HydrogenSulfide", "H2S"), ("n-Heptane", "nC7H16")])
def test_database_critical_constants_vs_coolprop(fluid, cid) -> None:
    c = DB.get(cid)
    assert c.tc == pytest.approx(CP.PropsSI("Tcrit", fluid), rel=0.005)
    assert c.pc == pytest.approx(CP.PropsSI("pcrit", fluid), rel=0.02)
    assert c.mw == pytest.approx(CP.PropsSI("molarmass", fluid) * 1000.0, rel=0.001)


@pytest.mark.parametrize("fluid,cid,tol", [("n-Butane", "nC4H10", 0.01), ("Propane", "C3H8", 0.01),
                                           ("Benzene", "C6H6", 0.01), ("n-Hexane", "nC6H14", 0.01)])
def test_liquid_density_15c_vs_coolprop(fluid, cid, tol) -> None:
    ref = CP.PropsSI("D", "T", 288.15, "Q", 0, fluid)
    assert DB.get(cid).liquid_density_15c == pytest.approx(ref, rel=tol)


def test_database_matches_chemicals_library() -> None:
    chemicals = pytest.importorskip("chemicals")
    for c in DB.all():
        if c.tc is not None:
            assert c.tc == pytest.approx(chemicals.Tc(c.cas), rel=1e-9), c.id
        if c.hf_ig_298 is not None:
            assert c.hf_ig_298 == pytest.approx(chemicals.Hfg(c.cas), rel=1e-9), c.id


def test_standard_gibbs_energies_vs_nbs_tables() -> None:
    # NBS (Wagman et al. 1982) ΔfG° at 298.15 K, kJ/mol
    ref = {"CO": -137.168, "CO2": -394.359, "H2O": -228.572, "CH4": -50.72, "NH3": -16.45, "SO2": -300.194,
           "H2S": -33.56}
    for cid, g in ref.items():
        assert DB.get(cid).gf_ig_298 / 1000 == pytest.approx(g, abs=0.6), cid
