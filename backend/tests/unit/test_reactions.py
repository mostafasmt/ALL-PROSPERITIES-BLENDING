"""Formula parsing, reaction balancing, thermochemistry and reactor models."""

from __future__ import annotations

import math

import pytest

from apb.core.errors import ConvergenceError, NotFoundError, ValidationError
from apb.reactions.formula import molar_mass, parse_formula
from apb.reactions.hds import HDSInput, hydrotreater
from apb.reactions.library import LIBRARY, get
from apb.reactions.reactors import (
    RateLaw,
    ReactionSpec,
    conversion_reactor,
    equilibrium_reactor,
    kinetic_reactor,
)
from apb.reactions.stoichiometry import balance, parse_reaction, reaction_thermo, resolve_species


class TestFormula:
    @pytest.mark.parametrize("formula,elements,charge", [
        ("C7H16", {"C": 7, "H": 16}, 0),
        ("Ca(OH)2", {"Ca": 1, "O": 2, "H": 2}, 0),
        ("Al2(SO4)3", {"Al": 2, "S": 3, "O": 12}, 0),
        ("CuSO4·5H2O", {"Cu": 1, "S": 1, "O": 9, "H": 10}, 0),
        ("[Fe(CN)6]^4-", {"Fe": 1, "C": 6, "N": 6}, -4),
        ("SO4^2-", {"S": 1, "O": 4}, -2),
        ("NH4+", {"N": 1, "H": 4}, 1),
        ("HS-", {"H": 1, "S": 1}, -1),
        ("SO4--", {"S": 1, "O": 4}, -2),
        ("Fe+3", {"Fe": 1}, 3),
        ("Fe^+", {"Fe": 1}, 1),
        ("CH1.85S0.01", {"C": 1, "H": 1.85, "S": 0.01}, 0),
    ])
    def test_parse(self, formula, elements, charge) -> None:
        f = parse_formula(formula)
        assert f.elements == pytest.approx(elements) and f.charge == charge

    def test_phase_and_mass(self) -> None:
        f = parse_formula("H2O(l)")
        assert f.phase == "l" and f.molar_mass == pytest.approx(18.015)
        assert molar_mass({"C": 1, "O": 2}) == pytest.approx(44.009)

    @pytest.mark.parametrize("bad", ["", "Xx2", "C(H2", "C)", "H0", "2C", "c7h16", "SO4+-", "C" * 201, "CH4$", "(2)"])
    def test_invalid(self, bad) -> None:
        with pytest.raises(ValidationError):
            parse_formula(bad)

    def test_type(self) -> None:
        with pytest.raises(ValidationError):
            parse_formula(None)  # type: ignore[arg-type]


class TestReactions:
    def test_parse_and_residuals(self) -> None:
        r = parse_reaction("2 H2S + SO2 -> 3 S + 2 H2O", name="claus")
        assert r.is_balanced() and not r.reversible and r.nu["H2S"] == -2
        assert r.mass_residual() == pytest.approx(0.0, abs=1e-9)
        assert "3 S" in r.equation and r.to_dict()["balanced"]
        rev = parse_reaction("CO + H2O <=> CO2 + H2")
        assert rev.reversible and "<=>" in rev.equation
        assert parse_reaction("H2 + 1/2 O2 = H2O").nu["O2"] == -0.5

    def test_unbalanced(self) -> None:
        r = parse_reaction("H2 + O2 -> H2O")
        assert not r.is_balanced() and r.issues[0].code == "REACTION.UNBALANCED"
        with pytest.raises(ValidationError) as e:
            parse_reaction("H2 + O2 -> H2O", require_balanced=True)
        assert e.value.code == "REACTION.UNBALANCED"

    @pytest.mark.parametrize("bad", ["H2 + O2", "A -> B -> C", " -> H2O", "H2 + -> H2O", "0 H2 -> H2", "x" * 501])
    def test_parse_errors(self, bad) -> None:
        with pytest.raises(ValidationError):
            parse_reaction(bad)

    def test_charge_balance(self) -> None:
        assert parse_reaction("H2S + MDEA <=> C5H14NO2^+ + HS^-").is_balanced()
        assert not parse_reaction("H2S -> HS^- + H2").is_balanced()

    def test_species_resolution(self) -> None:
        sp, iss = resolve_species("nC4H10")
        assert sp.component_id == "nC4H10" and sp.formula == "C4H10"
        sp, iss = resolve_species("C4H10")
        assert sp.component_id is None and iss[0].code == "REACTION.AMBIGUOUS_SPECIES"
        sp, _ = resolve_species("S")
        assert sp.phase == "s"
        sp, _ = resolve_species("H2O(l)")
        assert sp.phase == "l"

    @pytest.mark.parametrize("reac,prod,expected", [
        (["C7H16", "O2"], ["CO2", "H2O"], "C7H16 + 11 O2 -> 7 CO2 + 8 H2O"),
        (["NH3", "O2"], ["NO", "H2O"], "4 NH3 + 5 O2 -> 4 NO + 6 H2O"),
        (["Fe^2+", "MnO4^-", "H^+"], ["Fe^3+", "Mn^2+", "H2O"],
         "5 Fe^2+ + MnO4^- + 8 H^+ -> 5 Fe^3+ + Mn^2+ + 4 H2O"),
        (["H2S", "SO2"], ["S", "H2O"], "2 H2S + SO2 -> 3 S + 2 H2O"),
    ])
    def test_balance(self, reac, prod, expected) -> None:
        r = balance(reac, prod)
        assert r.is_balanced() and r.equation == expected

    def test_balance_with_fractional_lump(self) -> None:
        r = balance(["CH1.8O0.5", "O2"], ["CO2", "H2O"])
        assert r.is_balanced()
        coeffs = [c for c, _ in r.reactants + r.products]
        assert all(float(c).is_integer() for c in coeffs)

    def test_balance_errors(self) -> None:
        with pytest.raises(ValidationError) as e:
            balance(["H2"], ["O2"])
        assert e.value.code == "REACTION.CANNOT_BALANCE"
        with pytest.raises(ValidationError) as e:
            balance(["H2", "O2"], ["H2O", "H2O2"])
        assert e.value.code == "REACTION.AMBIGUOUS_BALANCE"
        # O2 would have to be a product: a species must switch sides
        with pytest.raises(ValidationError) as e:
            balance(["H2O", "O2"], ["H2"])
        assert e.value.code == "REACTION.CANNOT_BALANCE"
        assert balance(["H2O"], ["H2O2", "H2"]).equation == "2 H2O -> H2O2 + H2"

    def test_library_reactions_all_balanced(self) -> None:
        for lr in LIBRARY:
            r = parse_reaction(lr.equation)
            assert r.is_balanced(), lr.id
            assert abs(r.mass_residual()) < 1e-6, lr.id
        assert get("wgs").category == "hydrogen_production"
        with pytest.raises(NotFoundError):
            get("nope")


class TestThermochemistry:
    def test_heats_of_reaction_against_reference_values(self) -> None:
        # NIST/JANAF-based values at 298.15 K (kJ/mol)
        cases = {"CH4 + 2 O2 -> CO2 + 2 H2O": -802.3,  # LHV basis (water vapour)
                 "CH4 + 2 O2 -> CO2 + 2 H2O(l)": -890.3,  # HHV basis
                 "CO + H2O <=> CO2 + H2": -41.2,
                 "H2S + 3/2 O2 -> SO2 + H2O": -518.0,
                 "CH4 + H2O <=> CO + 3 H2": 206.1}
        for eq, ref in cases.items():
            th = reaction_thermo(parse_reaction(eq))
            assert th.complete
            assert th.dh298 / 1000 == pytest.approx(ref, abs=1.5), eq

    def test_wgs_equilibrium_constant_vs_janaf(self) -> None:
        th = reaction_thermo(parse_reaction("CO + H2O <=> CO2 + H2"))
        # JANAF log10 Kf at 1000 K: CO2 20.677, CO 10.459, H2O 10.062 -> log10 K = 0.156
        assert math.log10(math.exp(th.ln_k(1000.0))) == pytest.approx(0.156, abs=0.03)
        assert th.ln_k(298.15) == pytest.approx(-th.dg298 / (8.314462618 * 298.15))
        d = th.to_dict(800.0)
        assert d["k"] > 1 and not d["extrapolated"]
        assert th.extrapolated(1500.0)

    def test_incomplete_thermo(self) -> None:
        th = reaction_thermo(parse_reaction("DBT + 2 H2 -> C12H10 + H2S"))
        assert not th.complete and "C12H10" in th.missing
        with pytest.raises(ValidationError):
            th.dh(300.0)
        assert th.to_dict(300.0)["complete"] is False


class TestReactors:
    def test_conversion_reactor_balances_and_duty(self) -> None:
        comb = parse_reaction("CH4 + 2 O2 -> CO2 + 2 H2O")
        r = conversion_reactor({"CH4": 10.0, "O2": 25.0, "N2": 94.0},
                               [ReactionSpec(comb, conversion=1.0, key_species="CH4")], t_in=298.15, t_out=298.15)
        assert r.outlet["CH4"] == 0.0 and r.outlet["CO2"] == pytest.approx(10.0)
        assert r.mass_in == pytest.approx(r.mass_out)
        assert all(abs(v["in"] - v["out"]) < 1e-9 for v in r.element_balance.values())
        th = reaction_thermo(comb)
        assert r.duty_kw == pytest.approx(10.0 * th.dh298 / 3600.0, rel=1e-9)
        assert r.selectivities["CO2"] == pytest.approx(1.0) and r.yields["H2O"] == pytest.approx(2.0)
        assert r.to_dict()["model"] == "conversion"

    def test_sequential_vs_parallel_and_extent(self) -> None:
        r1 = parse_reaction("C3H6 + H2 -> C3H8")
        r2 = parse_reaction("C3H8 + H2 -> CH4 + C2H6")
        inlet = {"C3H6": 10.0, "H2": 30.0}
        seq = conversion_reactor(inlet, [ReactionSpec(r1, 0.5, "C3H6"), ReactionSpec(r2, 0.5, "C3H8")])
        assert seq.outlet["C3H8"] == pytest.approx(2.5)
        par = conversion_reactor(inlet, [ReactionSpec(r1, 0.5, "C3H6"), ReactionSpec(r2, extent=1.0)],
                                 mode="parallel")
        assert par.outlet["C3H8"] == pytest.approx(4.0)
        with pytest.raises(ValidationError):
            conversion_reactor(inlet, [ReactionSpec(r1)], mode="batch")

    def test_conversion_reactor_errors(self) -> None:
        r = parse_reaction("CH4 + 2 O2 -> CO2 + 2 H2O")
        with pytest.raises(ValidationError) as e:
            conversion_reactor({"CH4": 10.0, "O2": 5.0}, [ReactionSpec(r, 1.0, "CH4")])
        assert e.value.code == "REACTOR.INFEASIBLE_EXTENT" and e.value.context["limiting"] == "O2"
        with pytest.raises(ValidationError):
            conversion_reactor({"CH4": 1.0}, [ReactionSpec(parse_reaction("H2 + O2 -> H2O"), 0.5)])
        with pytest.raises(ValidationError):
            conversion_reactor({"CH4": -1.0}, [ReactionSpec(r, 0.5)])
        with pytest.raises(ValidationError):
            conversion_reactor({"CH4": 1.0, "O2": 5}, [ReactionSpec(r, 1.5)])
        with pytest.raises(ValidationError):
            conversion_reactor({"CH4": 1.0, "O2": 5}, [ReactionSpec(r, 0.5, "CO2")])
        no_thermo = conversion_reactor({"DBT": 1.0, "H2": 5.0},
                                       [ReactionSpec(parse_reaction("DBT + 2 H2 -> C12H10 + H2S"), 0.9)],
                                       t_in=600.0, t_out=600.0)
        assert no_thermo.duty_kw is None and any(i.code == "REACTOR.NO_DUTY" for i in no_thermo.issues)

    def test_wgs_equilibrium_analytic(self) -> None:
        wgs = parse_reaction("CO + H2O <=> CO2 + H2")
        r = equilibrium_reactor({"CO": 1.0, "H2O": 1.0}, [wgs], 1000.0, 1e5)
        k = math.exp(reaction_thermo(wgs).ln_k(1000.0))
        x = math.sqrt(k) / (1 + math.sqrt(k))  # equimolar feed, Δn = 0
        assert r.outlet["CO2"] == pytest.approx(x, rel=1e-8)
        assert r.extra["equilibrium"][0]["ln_Q"] == pytest.approx(r.extra["equilibrium"][0]["ln_K"], abs=1e-8)

    def test_multi_reaction_equilibrium(self) -> None:
        rx = [parse_reaction("CH4 + H2O <=> CO + 3 H2"), parse_reaction("CO + H2O <=> CO2 + H2")]
        r = equilibrium_reactor({"CH4": 1.0, "H2O": 3.0}, rx, 1100.0, 20e5)
        for a in r.extra["equilibrium"]:
            assert a["ln_Q"] == pytest.approx(a["ln_K"], abs=1e-4)
        assert all(abs(v["in"] - v["out"]) < 1e-8 for v in r.element_balance.values())

    def test_equilibrium_with_condensed_species_and_override(self) -> None:
        claus = parse_reaction("2 H2S + SO2 <=> 3 S + 2 H2O")
        r = equilibrium_reactor({"H2S": 2.0, "SO2": 1.0, "N2": 5.0}, [claus], 500.0, 1.3e5)
        assert 0.9 < r.outlet["S"] / 3.0 < 1.0
        ov = equilibrium_reactor({"CO": 1.0, "H2O": 1.0}, [parse_reaction("CO + H2O <=> CO2 + H2")], 1000.0, 1e5,
                                 k_override=[4.0])
        assert ov.outlet["CO2"] == pytest.approx(2.0 / 3.0)
        with pytest.raises(ValidationError):
            equilibrium_reactor({"CO": 1.0}, [parse_reaction("CO + H2O <=> CO2 + H2")], 1000.0, 1e5,
                                k_override=[-1.0])
        with pytest.raises(ValidationError):
            equilibrium_reactor({"DBT": 1.0, "H2": 2.0}, [parse_reaction("DBT + 2 H2 <=> C12H10 + H2S")], 600, 1e5)
        with pytest.raises(ValidationError):
            equilibrium_reactor({"CO": 1.0}, [parse_reaction("CO + H2O <=> CO2 + H2")], -5, 1e5)

    def test_first_order_pfr_matches_analytic(self) -> None:
        # liquid-phase A -> B, first order: F_A = F_A0 exp(-k V/Q)
        rx = parse_reaction("nC4H10 -> iC4H10")
        k = 2.0  # 1/h
        r = kinetic_reactor({"nC4H10": 10.0}, [RateLaw(rx, k0=k, ea=0.0)], t=350.0, volume=1.0, phase="liquid",
                            volumetric_flow=2.0)
        assert r.outlet["nC4H10"] == pytest.approx(10.0 * math.exp(-k * 1.0 / 2.0), rel=1e-6)
        assert r.profile and len(r.profile["x"]) == 50

    def test_batch_with_deactivation_and_reversible(self) -> None:
        rx = parse_reaction("nC4H10 -> iC4H10")
        fresh = kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], reactor="batch", t=350.0, volume=1.0,
                                residence_time=1.0)
        aged = kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], reactor="batch", t=350.0, volume=1.0,
                               residence_time=1.0, deactivation="exponential", kd=1.0)
        assert fresh.outlet["nC4H10"] == pytest.approx(math.exp(-1.0), rel=1e-6)
        # a(t) = exp(-t): ln(N0/N) = 1 - exp(-1)
        assert aged.outlet["nC4H10"] == pytest.approx(math.exp(-(1 - math.exp(-1))), rel=1e-6)
        hyp = kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], reactor="batch", t=350.0, volume=1.0,
                              residence_time=1.0, deactivation="hyperbolic", kd=1.0)
        assert hyp.outlet["nC4H10"] == pytest.approx(math.exp(-math.log(2.0)), rel=1e-6)
        rev = kinetic_reactor({"nC4H10": 10.0}, [RateLaw(parse_reaction("nC4H10 <=> iC4H10"), 50.0, 0.0,
                                                         reversible=True)], t=450.0, p=20e5, volume=50.0)
        k_eq = math.exp(reaction_thermo(parse_reaction("nC4H10 <=> iC4H10")).ln_k(450.0))
        assert rev.outlet["iC4H10"] / rev.outlet["nC4H10"] == pytest.approx(k_eq, rel=1e-3)

    def test_kinetic_errors(self) -> None:
        rx = parse_reaction("nC4H10 -> iC4H10")
        with pytest.raises(ValidationError):
            kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], t=350.0, volume=1.0, phase="liquid")
        with pytest.raises(ValidationError):
            kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], reactor="batch", t=350.0, volume=1.0)
        with pytest.raises(ValidationError):
            kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], t=-1.0, volume=1.0)
        with pytest.raises(ValidationError):
            kinetic_reactor({"nC4H10": 1.0}, [RateLaw(rx, 1.0, 0.0)], reactor="batch", t=350.0, volume=1.0,
                            residence_time=1.0, deactivation="weird", kd=1.0)
        with pytest.raises(ValidationError):
            kinetic_reactor({"DBT": 1.0, "H2": 1.0}, [RateLaw(parse_reaction("DBT + 2 H2 <=> C12H10 + H2S"), 1.0,
                                                             0.0, reversible=True)], t=600.0, volume=1.0)


class TestHydrotreater:
    base = dict(feed_mass_flow=100000.0, feed_sulfur_wt=1.2, feed_density=850.0, lhsv=1.5, temperature=623.15,
                k0=1.8e10, ea=110000.0)

    def test_first_order_analytic_and_balances(self) -> None:
        r = hydrotreater(HDSInput(**{**self.base, "order": 1.0}))
        k = 1.8e10 * math.exp(-110000.0 / (8.314462618 * 623.15))
        assert r.product_sulfur_wt == pytest.approx(1.2 * math.exp(-k / 1.5), rel=1e-12)
        assert r.mass_balance["in"] == pytest.approx(r.mass_balance["out"], rel=1e-12)
        sb = r.sulfur_balance
        assert sb["in"] == pytest.approx(sb["product"] + sb["h2s"], rel=1e-10)
        assert r.h2_consumption_nm3_per_m3 > 0
        assert r.h2_consumption_scf_per_bbl == pytest.approx(r.h2_consumption_nm3_per_m3 * 5.93, rel=0.02)
        assert r.to_dict()["assumptions"]

    def test_nth_order_hdn_and_heat(self) -> None:
        r = hydrotreater(HDSInput(**self.base, order=1.5, feed_nitrogen_wt=0.02, k0_hdn=1e9, ea_hdn=110000.0,
                                  heat_per_mol_h2=-40000.0, h2_partial_pressure=60.0, h2_order=0.5,
                                  olefin_saturation_h2=0.0005))
        k = 1.8e10 * math.exp(-110000.0 / (8.314462618 * 623.15)) * 60.0**0.5
        assert r.product_sulfur_wt == pytest.approx((1.2 ** -0.5 + 0.5 * k / 1.5) ** -2, rel=1e-10)
        assert 0 < r.hdn_conversion < 1 and r.heat_release_kw < 0
        nb = r.nitrogen_balance
        assert nb["in"] == pytest.approx(nb["product"] + nb["nh3"], rel=1e-10)
        assert r.mass_balance["in"] == pytest.approx(r.mass_balance["out"], rel=1e-12)

    def test_edge_cases(self) -> None:
        zero = hydrotreater(HDSInput(**{**self.base, "feed_sulfur_wt": 0.0}))
        assert zero.product_sulfur_wt == 0.0 and zero.hds_conversion == 0.0
        full = hydrotreater(HDSInput(**{**self.base, "k0": 1e12}, order=0.5))
        assert full.product_sulfur_wt == 0.0
        hot = hydrotreater(HDSInput(**{**self.base, "temperature": 700.0}, feed_nitrogen_wt=0.01))
        codes = [i.code for i in hot.issues]
        assert "HDS.HIGH_T" in codes and "HDS.NO_HDN" in codes and "HDS.ULTRA_LOW" in codes
        for bad in ({"lhsv": 0.0}, {"feed_sulfur_wt": 20.0}, {"activity": 0.0}, {"order": 0.0}):
            with pytest.raises(ValidationError):
                hydrotreater(HDSInput(**{**self.base, **bad}))


def test_convergence_error_type() -> None:
    assert issubclass(ConvergenceError, Exception)
