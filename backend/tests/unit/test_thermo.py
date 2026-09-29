"""Component database, cubic EOS, flash and activity models."""

from __future__ import annotations

import math

import numpy as np
import pytest

from apb.core.errors import NotFoundError, ValidationError
from apb.thermo.activity import excess_gibbs_rt, modified_raoult_bubble_p, nrtl_ln_gamma, wilson_ln_gamma
from apb.thermo.components import ComponentDB, CpPolynomial, default_db
from apb.thermo.eos import CubicEOS, wilson_k
from apb.thermo.flash import bubble_pressure, dew_pressure, pt_flash, rachford_rice

DB = default_db()


class TestComponentDB:
    def test_lookup(self) -> None:
        assert DB.get("methane").id == "CH4"
        assert DB.get("7783-06-4").id == "H2S"
        assert DB.get("h2s").formula == "H2S"
        assert "CH4" in DB and 5 not in DB
        assert len(DB.by_formula("C4H10")) == 2  # n- and iso-butane
        with pytest.raises(NotFoundError):
            DB.get("unobtainium")
        assert DB.find("unobtainium") is None
        d = DB.get("methane").to_dict()
        assert d["cp_ig_poling"]["tmax"] == 1000.0 and d["sources"]["tc"]

    def test_every_record_is_sourced_and_physical(self) -> None:
        for c in DB.all():
            assert c.mw > 0
            for field in ("tc", "pc", "omega", "hf_ig_298"):
                if getattr(c, field) is not None:
                    assert c.sources.get(field), (c.id, field)
            if c.tc is not None:
                assert c.tc > 0 and c.pc > 0
            if c.tb is not None and c.tc is not None:
                assert c.tb < c.tc

    def test_standard_state_elements(self) -> None:
        s = DB.get("S")
        assert s.condensed and s.hf == 0.0 and s.gf == 0.0

    def test_cp_polynomial_integration(self) -> None:
        cp = DB.get("CH4").cp_poly
        # integral equals numerical quadrature
        ts = np.linspace(300, 900, 20001)
        num = np.trapezoid([cp.cp(t) for t in ts], ts)
        assert cp.delta_h(300, 900) == pytest.approx(num, rel=1e-6)
        assert cp.delta_h(900, 300) == pytest.approx(-num, rel=1e-6)
        nums = np.trapezoid([cp.cp(t) / t for t in ts], ts)
        assert cp.delta_s(300, 900) == pytest.approx(nums, rel=1e-6)
        # constant continuation outside the validity range
        assert cp.cp(2000) == cp.cp(cp.tmax) and cp.extrapolated(2000) and not cp.extrapolated(500)
        assert cp.delta_h(1000, 1500) == pytest.approx(500 * cp.cp(1000))
        assert cp.delta_h(20, 50) == pytest.approx(30 * cp.cp(cp.tmin))
        # JANAF: H(1000 K) - H(298.15 K) for methane = 38.18 kJ/mol
        assert cp.delta_h(298.15, 1000) == pytest.approx(38180, rel=0.015)

    def test_custom_db(self) -> None:
        db = ComponentDB([])
        db.add(DB.get("CO2"))
        assert db.get("carbon dioxide").id == "CO2"
        assert CpPolynomial(100, 200, (3.5,)).cp(150) == pytest.approx(3.5 * 8.314462618)


class TestEOS:
    def test_pure_psat_consistency(self) -> None:
        for model in ("PR", "SRK"):
            eos = CubicEOS([DB.get("propane")], model)
            p = eos.psat(300.0)
            zl, zv = eos.z(300.0, p, [1], "liquid"), eos.z(300.0, p, [1], "vapor")
            assert zl < zv
            assert eos.ln_phi(300.0, p, [1], zl)[0] == pytest.approx(eos.ln_phi(300.0, p, [1], zv)[0], abs=1e-8)

    def test_acentric_factor_definition(self) -> None:
        # by construction of the alpha function, Psat(0.7 Tc) ~ Pc 10^-(1+omega)
        for name in ("n-hexane", "n-butane", "propane"):
            c = DB.get(name)
            eos = CubicEOS([c], "PR")
            p = eos.psat(0.7 * c.tc)
            assert math.log10(c.pc / p) - 1.0 == pytest.approx(c.omega, abs=0.02)

    def test_ideal_gas_limit(self) -> None:
        eos = CubicEOS([DB.get("N2")], "PR")
        assert eos.z(300.0, 100.0, [1.0]) == pytest.approx(1.0, abs=1e-4)
        assert eos.density(300.0, 101325.0, [1.0]) == pytest.approx(101325 * 0.0280134 / (8.314462618 * 300), rel=1e-3)
        assert eos.molar_volume(300.0, 101325.0, [1.0]) > 0.02
        assert abs(eos.enthalpy_departure(300.0, 100.0, [1.0])) < 1.0

    def test_mixture_and_errors(self) -> None:
        comps = [DB.get("methane"), DB.get("ethane")]
        eos = CubicEOS(comps, "SRK", kij=[[0, 0.01], [0.01, 0]])
        phi = eos.phi(250.0, 3e6, [0.7, 0.3], "vapor")
        assert phi.shape == (2,) and np.all(phi > 0)
        assert eos.enthalpy_departure(250.0, 3e6, [0.7, 0.3]) < 0  # real gas has lower enthalpy
        with pytest.raises(ValidationError):
            CubicEOS(comps, "vdW")
        with pytest.raises(ValidationError):
            CubicEOS(comps, "PR", kij=[[0]])
        with pytest.raises(ValidationError):
            CubicEOS([DB.get("S")], "PR")
        with pytest.raises(ValidationError):
            eos.z(250.0, 1e6, [0.5, 0.5], "plasma")
        with pytest.raises(ValidationError):
            eos.z(250.0, 1e6, [-0.5, 1.5])
        with pytest.raises(ValidationError):
            eos.z(250.0, 1e6, [0.0, 0.0])
        with pytest.raises(ValidationError):
            CubicEOS([DB.get("methane")]).psat(250.0)
        assert wilson_k(comps, 250.0, 1e6)[0] > wilson_k(comps, 250.0, 1e6)[1]


class TestFlash:
    comps = [DB.get(x) for x in ("methane", "ethane", "propane", "n-butane", "n-pentane", "n-hexane")]
    z = [0.5, 0.1, 0.1, 0.1, 0.1, 0.1]

    def test_rachford_rice(self) -> None:
        z, k = np.array([0.5, 0.5]), np.array([2.0, 0.5])
        beta = rachford_rice(z, k)
        assert beta == pytest.approx(0.5)
        assert rachford_rice(z, np.array([2.0, 3.0])) > 1
        assert rachford_rice(z, np.array([0.2, 0.3])) < 0

    def test_two_phase_flash_conservation_and_equilibrium(self) -> None:
        eos = CubicEOS(self.comps, "PR")
        r = pt_flash(eos, self.z, 300.0, 3e6)
        assert r.phase == "two-phase" and 0 < r.beta < 1
        x, y = np.array(r.x), np.array(r.y)
        assert np.allclose(r.beta * y + (1 - r.beta) * x, self.z, atol=1e-8)  # material balance
        fl = x * np.exp(eos.ln_phi(300.0, 3e6, x, r.z_liquid))
        fv = y * np.exp(eos.ln_phi(300.0, 3e6, y, r.z_vapor))
        assert np.allclose(fl, fv, rtol=1e-7)  # iso-fugacity
        assert r.to_dict()["phase"] == "two-phase"

    def test_single_phase_detection(self) -> None:
        eos = CubicEOS(self.comps, "PR")
        assert pt_flash(eos, self.z, 300.0, 1e5).phase == "vapor"
        assert pt_flash(eos, [0, 0, 0, 0.2, 0.3, 0.5], 300.0, 3e6).phase == "liquid"
        with pytest.raises(ValidationError):
            pt_flash(eos, self.z, -1, 1e5)
        with pytest.raises(ValidationError):
            pt_flash(eos, [1.0], 300, 1e5)

    def test_pure_component_flash(self) -> None:
        eos = CubicEOS([DB.get("propane")], "PR")
        assert pt_flash(eos, [1.0], 300.0, 2e6).phase == "liquid"
        assert pt_flash(eos, [1.0], 300.0, 5e5).phase == "vapor"
        assert pt_flash(eos, [1.0], 400.0, 5e6).phase == "vapor"  # supercritical

    def test_bubble_and_dew_points(self) -> None:
        eos = CubicEOS(self.comps, "PR")
        x = [0.0, 0.0, 0.3, 0.3, 0.2, 0.2]
        pb, y = bubble_pressure(eos, x, 300.0)
        assert sum(y) == pytest.approx(1.0) and y[2] > x[2]  # vapour enriched in the light component
        r = pt_flash(eos, x, 300.0, pb * 0.98)
        assert r.phase == "two-phase" and r.beta < 0.1
        yd = [0.8, 0.1, 0.05, 0.03, 0.01, 0.01]
        pd, xd = dew_pressure(eos, yd, 250.0)
        assert pd > 0 and sum(xd) == pytest.approx(1.0)


class TestActivity:
    def test_reduce_to_ideal(self) -> None:
        assert np.allclose(nrtl_ln_gamma([0.3, 0.7], [[0, 0], [0, 0]], [[0, 0.3], [0.3, 0]]), 0)
        assert np.allclose(wilson_ln_gamma([0.3, 0.7], [[1, 1], [1, 1]]), 0)

    @pytest.mark.parametrize("model", ["nrtl", "wilson"])
    def test_gibbs_duhem(self, model: str) -> None:
        tau, alpha = [[0, 1.2], [0.8, 0]], [[0, 0.3], [0.3, 0]]
        lam = [[1, 0.4], [0.7, 1]]

        def lng(x1: float) -> np.ndarray:
            x = [x1, 1 - x1]
            return nrtl_ln_gamma(x, tau, alpha) if model == "nrtl" else wilson_ln_gamma(x, lam)

        for x1 in (0.2, 0.5, 0.8):
            h = 1e-6
            d = (lng(x1 + h) - lng(x1 - h)) / (2 * h)
            assert x1 * d[0] + (1 - x1) * d[1] == pytest.approx(0.0, abs=1e-6)

    def test_bubble_and_excess(self) -> None:
        lng = nrtl_ln_gamma([0.5, 0.5], [[0, 1.0], [1.0, 0]], [[0, 0.3], [0.3, 0]])
        p, y = modified_raoult_bubble_p([0.5, 0.5], np.exp(lng), [100.0, 50.0])
        assert p > 75.0 and y.sum() == pytest.approx(1.0)  # positive deviation
        assert excess_gibbs_rt([0.5, 0.5], lng) > 0

    def test_errors(self) -> None:
        with pytest.raises(ValidationError):
            nrtl_ln_gamma([0.5, 0.5], [[0]], [[0]])
        with pytest.raises(ValidationError):
            wilson_ln_gamma([0.5, 0.5], [[1, -1], [1, 1]])
        with pytest.raises(ValidationError):
            wilson_ln_gamma([-1, 0], [[1, 1], [1, 1]])
