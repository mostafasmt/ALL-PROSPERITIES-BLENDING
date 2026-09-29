"""Refinery network balance/reconciliation and data import/export."""

from __future__ import annotations

import math

import numpy as np
import pytest

from apb.core.errors import ValidationError
from apb.io.serialization import material_from_dict, material_to_dict
from apb.io.tables import (
    blend_result_rows,
    materials_from_rows,
    read_csv_rows,
    read_xlsx_sheets,
    to_csv,
    to_xlsx,
)
from apb.models.material import StreamRole
from apb.refinery.balance import closure, reconcile
from apb.refinery.network import Network, Node, NodeType, Stream


def simple_network(m_in=100.0, m1=60.0, m2=41.0, std=1.0) -> Network:
    return Network([Node("in", "In", NodeType.RECEIPT), Node("u", "Unit", NodeType.UNIT),
                    Node("out", "Out", NodeType.DISPATCH)],
                   [Stream("f", "feed", "in", "u", StreamRole.FEED, m_in, std, composition={"sulfur": 1.0}),
                    Stream("p1", "p1", "u", "out", StreamRole.PRODUCT, m1, std, composition={"sulfur": 0.5}),
                    Stream("p2", "p2", "u", "out", StreamRole.PRODUCT, m2, std, composition={"sulfur": 1.7})])


class TestNetwork:
    def test_validation_errors(self) -> None:
        net = Network([Node("a", "a", NodeType.RECEIPT), Node("a", "dup", NodeType.UNIT),
                       Node("d", "d", NodeType.DISPATCH), Node("t", "t", NodeType.UNIT, inventory_change=5.0),
                       Node("lonely", "l", NodeType.UNIT), Node("r", "r", NodeType.RECEIPT)],
                      [Stream("s", "s", "a", "zz", StreamRole.FEED, 1.0), Stream("s", "dup", "d", "d"),
                       Stream("neg", "neg", "a", "d", StreamRole.PRODUCT, -1.0, -2.0, composition={"sulfur": 200}),
                       Stream("in", "in", "d", "a", StreamRole.FEED, 1.0),
                       Stream("role", "role", "r", "d", StreamRole.PRODUCT, 1.0)])
        codes = {i.code for i in net.validate()}
        assert {"NETWORK.DUPLICATE_NODE", "NETWORK.DUPLICATE_STREAM", "NETWORK.DANGLING", "NETWORK.SELF_LOOP",
                "NETWORK.NEGATIVE_FLOW", "NETWORK.BAD_STD", "NETWORK.BAD_COMPOSITION", "NETWORK.ISOLATED",
                "NETWORK.RECEIPT_INFLOW", "NETWORK.SINK_OUTFLOW", "NETWORK.ACCUMULATION",
                "NETWORK.ROLE"} <= codes
        with pytest.raises(ValidationError):
            closure(net)
        with pytest.raises(ValidationError):
            reconcile(net)
        with pytest.raises(ValidationError):
            net.node("missing")
        assert net.to_dict()["nodes"]


class TestClosure:
    def test_overall_node_and_element(self) -> None:
        rep = closure(simple_network())
        o = rep.overall
        assert o["complete"] and o["unaccounted"] == pytest.approx(-1.0)
        assert o["closure_pct"] == pytest.approx(101.0)
        (node,) = rep.nodes
        assert node.imbalance == pytest.approx(-1.0) and node.status == "open"
        s = rep.elements["sulfur"]
        assert s["in"] == pytest.approx(1.0) and s["out"] == pytest.approx(0.3 + 0.697)
        assert {i.code for i in rep.issues} >= {"BALANCE.UNACCOUNTED", "BALANCE.NODE_OPEN"}
        assert rep.by_role["product"] == pytest.approx(101.0)
        assert rep.to_dict()["overall"]["feeds"] == 100.0

    def test_incomplete_and_tanks(self) -> None:
        net = Network([Node("in", "In", NodeType.RECEIPT), Node("tk", "Tank", NodeType.TANK, inventory_change=10.0),
                       Node("out", "Out", NodeType.DISPATCH), Node("fl", "Flare", NodeType.FLARE),
                       Node("burn", "Furnace", NodeType.COMBUSTION), Node("loss", "Loss", NodeType.LOSS),
                       Node("st", "Steam", NodeType.UTILITY)],
                      [Stream("a", "a", "in", "tk", StreamRole.FEED, 100.0),
                       Stream("b", "b", "tk", "out", StreamRole.PRODUCT, None, composition={"sulfur": 0.1}),
                       Stream("c", "c", "tk", "fl", StreamRole.FLARE, 1.0),
                       Stream("d", "d", "tk", "burn", StreamRole.FUEL, 2.0),
                       Stream("e", "e", "tk", "loss", StreamRole.LOSS, 0.5),
                       Stream("f", "f", "st", "tk", StreamRole.UTILITY, 5.0),
                       Stream("g", "g", "tk", "st", StreamRole.UTILITY, 4.0)])
        rep = closure(net)
        assert not rep.overall["complete"] and rep.nodes[0].status == "incomplete"
        assert "BALANCE.INCOMPLETE" in {i.code for i in rep.issues}
        rec = reconcile(net)
        b = next(v for v in rec.variables if v.id == "b")
        assert b.reconciled == pytest.approx(100 + 5 - 1 - 2 - 0.5 - 4 - 10, abs=1e-6)
        assert rec.closure_after.overall["unaccounted"] == pytest.approx(0.0, abs=1e-6)


class TestReconciliation:
    def test_analytic_equal_weights(self) -> None:
        # one balance f = p1 + p2 with equal sigmas: the imbalance r = -1 is spread equally
        rec = reconcile(simple_network())
        vals = {v.id: v.reconciled for v in rec.variables}
        assert vals["f"] == pytest.approx(100 + 1 / 3)
        assert vals["p1"] == pytest.approx(60 - 1 / 3)
        assert vals["p2"] == pytest.approx(41 - 1 / 3)
        assert vals["f"] == pytest.approx(vals["p1"] + vals["p2"])
        g = rec.global_test
        assert g["dof"] == 1 and g["gamma"] == pytest.approx(1.0 / 3.0)  # r² / (3 σ²)
        assert g["passed"] and all(v.redundant for v in rec.variables)
        assert rec.to_dict()["variables"]

    def test_weighting_by_uncertainty(self) -> None:
        net = simple_network()
        net.streams[0].std = 0.01  # feed meter very accurate -> almost no adjustment
        rec = reconcile(net)
        f = next(v for v in rec.variables if v.id == "f")
        assert abs(f.adjustment) < 1e-3

    def test_gross_error_detection(self) -> None:
        rec = reconcile(simple_network(m2=60.0))  # 19 units off with sigma 1
        assert rec.global_test["passed"] is False
        assert any(v.suspect for v in rec.variables)
        assert "RECON.GROSS_ERROR" in {i.code for i in rec.issues}

    def test_default_uncertainty_and_unobservable(self) -> None:
        net = Network([Node("in", "In", NodeType.RECEIPT), Node("u", "U", NodeType.UNIT),
                       Node("o", "O", NodeType.DISPATCH)],
                      [Stream("f", "f", "in", "u", StreamRole.FEED, 100.0),
                       Stream("x", "x", "u", "o", StreamRole.PRODUCT, None),
                       Stream("y", "y", "u", "o", StreamRole.PRODUCT, None)])
        rec = reconcile(net)
        assert rec.global_test["dof"] == 0 and rec.global_test["passed"] is None
        codes = {i.code for i in rec.issues}
        assert {"RECON.UNOBSERVABLE", "RECON.NO_REDUNDANCY", "RECON.NON_REDUNDANT"} <= codes
        assert any("1 %" in a for a in rec.assumptions)

    def test_negative_reconciled_flow_flagged(self) -> None:
        net = Network([Node("in", "In", NodeType.RECEIPT), Node("u", "U", NodeType.UNIT),
                       Node("o", "O", NodeType.DISPATCH)],
                      [Stream("f", "f", "in", "u", StreamRole.FEED, 100.0, 0.01),
                       Stream("x", "x", "u", "o", StreamRole.PRODUCT, 150.0, 0.01),
                       Stream("y", "y", "u", "o", StreamRole.PRODUCT, None)])
        rec = reconcile(net)
        y = next(v for v in rec.variables if v.id == "y")
        assert y.reconciled == pytest.approx(-50.0)
        assert "RECON.NEGATIVE" in {i.code for i in rec.issues}

    def test_sample_refinery(self, samples) -> None:
        net = samples.network
        rep = closure(net)
        # the unmeasured CDU off-gas is internal: the refinery boundary balance is complete
        assert rep.overall["complete"] is True
        assert rep.overall["unaccounted"] == pytest.approx(800.0)
        assert {n.node_id for n in rep.nodes if n.status == "incomplete"} == {"cdu", "fg_header"}
        rec = reconcile(net)
        assert rec.closure_after.overall["complete"]
        assert rec.closure_after.overall["unaccounted"] == pytest.approx(0.0, abs=1e-6)
        assert all(math.isfinite(v.reconciled) for v in rec.variables if v.observable)


class TestIO:
    def test_wide_csv(self, registry) -> None:
        text = ("material_id,material_name,density [kg/m3],sulfur [ppmw],kinematic_viscosity@40C [cSt],"
                "junk column,flash_point [degC]\nulsd,ULSD,835,8,3.0,,65\nlco,LCO,934,4000,3.5,,\n")
        mats, issues = materials_from_rows(read_csv_rows(text.encode()), registry)
        assert [m.id for m in mats] == ["ulsd", "lco"]
        assert mats[0].value("sulfur") == pytest.approx(0.0008)
        assert mats[0].value("kinematic_viscosity", 313.15) == pytest.approx(3.0)
        assert mats[1].value("flash_point") is None
        assert any(i.code == "IMPORT.COLUMN" for i in issues)

    def test_long_csv_with_distillation(self, registry) -> None:
        rows = read_csv_rows(
            "material_id,material_name,property,value,unit,quality,uncertainty,temperature,temperature_unit\n"
            "k,Kero,density,800,kg/m3,measured,0.5,15,degC\nk,Kero,flash_point,45,degC,,,,\nk,Kero,sulfur,,wt%,,,,\n")
        dist = [{"material_id": "k", "curve_type": "D86", "percent": p, "temperature": t, "unit": "degC"}
                for p, t in ((0, 150), (50, 200), (100, 260))]
        dist.append({"material_id": "ghost", "curve_type": "D86", "percent": 0, "temperature": 1})
        mats, issues = materials_from_rows(rows, registry, dist)
        (m,) = mats
        assert m.properties.best("density").uncertainty.std == pytest.approx(0.5)
        assert m.distillation[0].curve_type.value == "D86"
        assert any(i.code == "IMPORT.ORPHAN_CURVE" for i in issues)

    @pytest.mark.parametrize("text,msg", [
        ("material_id,property,value\n,density,800\n", "material_id"),
        ("material_id,property,value,unit\nx,density,abc,kg/m3\n", "not a number"),
        ("material_name,density [kg/m3]\nx,800\n", "material_id"),
        ("material_id,density [kg/m3]\n,800\n", "material_id"),
    ])
    def test_import_errors(self, registry, text, msg) -> None:
        with pytest.raises(ValidationError) as e:
            materials_from_rows(read_csv_rows(text), registry)
        assert msg in str(e.value)
        with pytest.raises(ValidationError):
            materials_from_rows([], registry)

    def test_xlsx_round_trip_and_csv_injection(self, registry, engine, samples) -> None:
        cols, rows = ["material_id", "density [kg/m3]"], [{"material_id": "x", "density [kg/m3]": 812.5}]
        data = to_xlsx({"materials": (cols, rows), "bad/name?": (["a"], [{"a": "=1+1"}])})
        sheets = read_xlsx_sheets(data)
        assert sheets["materials"][0]["density [kg/m3]"] == 812.5
        assert sheets["bad_name_"][0]["a"] == "'=1+1"  # formula neutralised
        mats, _ = materials_from_rows(sheets["materials"], registry)
        assert mats[0].value("density", 288.15) == pytest.approx(812.5)
        csv = to_csv(["a", "b"], [{"a": "=HYPERLINK()", "b": -5}, {"a": "@x", "b": "+1"}])
        assert "'=HYPERLINK()" in csv and ",-5" in csv and "'@x" in csv and "'+1" in csv
        res = engine.blend(samples.blends["diesel_pool"])
        c, r = blend_result_rows(res)
        assert "confidence" in c and len(r) == len(res.properties)

    def test_serialization_round_trip(self, registry, samples) -> None:
        for m in samples.materials.values():
            d = material_to_dict(m)
            m2, _ = material_from_dict(d, registry)
            for pv in m.properties:
                assert m2.properties.value(pv.property_id, pv.conditions.temperature) == pytest.approx(pv.value)
            assert len(m2.distillation) == len(m.distillation)
            for c1, c2 in zip(m.distillation, m2.distillation, strict=True):
                assert np.allclose(c1.temperatures, c2.temperatures)
            assert len(m2.property_curves) == len(m.property_curves)

    def test_serialization_errors(self, registry) -> None:
        with pytest.raises(ValidationError):
            material_from_dict({"name": "no id"}, registry)
        with pytest.raises(ValidationError):
            material_from_dict({"id": "x", "category": "not_a_category"}, registry)
        with pytest.raises(ValidationError):
            material_from_dict({"id": "x", "properties": [{"value": 1}]}, registry)
        with pytest.raises(ValidationError):  # mid-percent outside 0-100
            material_from_dict({"id": "x", "property_curves": [
                {"property": "sulfur", "points": [[150, 1]], "unit": "wt%"}]}, registry)
        with pytest.raises(ValidationError):
            material_from_dict({"id": "x", "properties": [{"property": "x"}] * 2001}, registry)
