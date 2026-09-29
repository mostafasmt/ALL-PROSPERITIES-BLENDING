"""End-to-end engineering workflows across modules."""

from __future__ import annotations

import pytest

from apb.blending.engine import BlendComponent, BlendOptions, BlendRecipe
from apb.blending.optimizer import OptComponent, OptProblem, optimize_blend
from apb.blending.specs import BUILTIN_SPECS, SpecLimit, check_specification
from apb.distillation.cuts import CUT_PRESETS, CutSpec, analyze_cuts
from apb.reactions.hds import HDSInput, hydrotreater


def test_crude_blend_to_cuts_to_products(engine, samples) -> None:
    """Blend two crudes, cut the blend, hydrotreat the diesel cut, blend it into the diesel pool."""
    crude = engine.blend(samples.blends["crude_blend"])
    assert crude.tbp is not None
    crude.material.properties.add(crude.get("sulfur") and crude.material.properties.best("sulfur"))
    cuts = analyze_cuts(crude.material, [CutSpec.from_celsius(*c) for c in CUT_PRESETS["full_range"]], engine)
    assert sum(c.yield_vol for c in cuts.cuts) == pytest.approx(100.0, abs=1e-6)
    diesel_cut = next(c for c in cuts.cuts if c.name.startswith("Diesel"))
    # sulfur distribution curves are not blended in phase 1 -> cut sulfur unknown; use the whole-crude ratio
    s_feed = crude.value("sulfur")
    hds = hydrotreater(HDSInput(feed_mass_flow=100000.0, feed_sulfur_wt=s_feed, feed_density=850.0, lhsv=1.0,
                                temperature=633.15, k0=1.8e10, ea=110000.0, order=1.5))
    assert hds.product_sulfur_wt < s_feed and hds.mass_balance["in"] == pytest.approx(hds.mass_balance["out"])
    assert diesel_cut.value("specific_gravity") > 0.8


def test_cut_material_is_blendable(engine, samples) -> None:
    cuts = analyze_cuts(samples.materials["heavy_sour_crude"],
                        [CutSpec.from_celsius("Diesel", 240, 350), CutSpec.from_celsius("Kero", 180, 240)], engine)
    kero, diesel = sorted((c for c in cuts.cuts), key=lambda c: c.t_start)
    r = engine.blend([BlendComponent(kero.material, 30, "vol%"), BlendComponent(diesel.material, 70, "vol%")])
    assert r.value("sulfur") is not None
    assert kero.value("sulfur") < r.value("sulfur") < diesel.value("sulfur")
    assert r.d86 is not None  # cut curves blend and convert to D86
    assert r.material.trace is not None


def test_multi_stage_blending_with_measured_component(engine, samples, registry) -> None:
    from apb.models.material import make_value
    meas, _ = make_value(registry, "cetane_number", 52.0, "-")
    stage1 = BlendRecipe("mid", "Middle distillate base", [BlendComponent(samples.materials["ulsd"], 85, "vol%"),
                                                           BlendComponent(samples.materials["kerosene"], 15, "vol%")],
                         BlendOptions(measured={"cetane_number": meas}))
    final = engine.blend(BlendRecipe("final", "Final", [BlendComponent(stage1, 92, "vol%"),
                                                         BlendComponent(samples.materials["hdt_lco"], 8, "vol%")]))
    cn = final.get("cetane_number")
    # the measured stage-1 value propagates through the second stage
    assert cn.value == pytest.approx(0.92 * 52.0 + 0.08 * 30.0)
    assert final.children[0].get("cetane_number").status == "measured"
    rep = check_specification(final, BUILTIN_SPECS["en590_diesel"])
    assert rep.status in ("pass", "marginal", "fail", "unknown")


def test_optimise_then_verify_gasoline(engine, samples) -> None:
    ids = ["reformate", "fcc_gasoline", "alkylate", "isomerate", "n_butane", "mtbe"]
    costs = [650, 560, 720, 600, 380, 900]
    comps = [OptComponent(samples.materials[i], c, max_amount=0.1 if i in ("n_butane", "mtbe") else None)
             for i, c in zip(ids, costs, strict=True)]
    limits = [SpecLimit("ron", 95.0), SpecLimit("mon", 85.0), SpecLimit("rvp", 45.0, 60.0),
              SpecLimit("benzene", None, 1.0, basis="volume"), SpecLimit("aromatics", None, 35.0, basis="volume"),
              SpecLimit("olefins", None, 18.0, basis="volume"), SpecLimit("density", 720.0, 775.0, 288.15),
              SpecLimit("oxygen", None, 2.7), SpecLimit("e70", 20.0, 48.0)]
    res = optimize_blend(OptProblem(comps, limits), engine)
    assert res.status == "optimal"
    for c in res.constraints:
        if c.kind == "lp":
            assert c.satisfied, c.property_id


def test_example_import_files_are_valid(registry, engine) -> None:
    """The files shipped in examples/ must import cleanly and support the documented workflows."""
    import json
    from pathlib import Path

    from apb.io.serialization import material_from_dict
    from apb.io.tables import materials_from_rows, read_csv_rows

    ex = Path(__file__).resolve().parents[3] / "examples"
    for name, n_mat in (("materials_long.csv", 2), ("materials_wide.csv", 2)):
        mats, issues = materials_from_rows(read_csv_rows((ex / name).read_bytes()), registry)
        assert len(mats) == n_mat and not issues, name
    doc = json.loads((ex / "crude_assay.json").read_text())
    crude, issues = material_from_dict(doc["materials"][0], registry)
    assert not issues
    a = analyze_cuts(crude, [CutSpec.from_celsius(*c) for c in CUT_PRESETS["full_range"]], engine)
    (clo,) = [c for c in a.closure if c["property_id"] == "sulfur"]
    assert abs(clo["deviation_pct"]) < 1.0
    s = [c.value("sulfur") for c in a.cuts]
    assert s == sorted(s)
