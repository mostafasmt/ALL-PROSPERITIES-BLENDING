"""Golden-file regression tests.

The sample recipes are blended and compared with stored reference results
(``tests/golden/data/*.json``). Any change in a calculated number, method,
status or confidence is flagged, so accidental changes to engineering results
cannot slip through. After an INTENDED change, regenerate with:

    APB_UPDATE_GOLDEN=1 pytest tests/golden
and review the diff in version control.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from apb.distillation.cuts import CUT_PRESETS, CutSpec, analyze_cuts

DATA = Path(__file__).parent / "data"
UPDATE = os.environ.get("APB_UPDATE_GOLDEN") == "1"


def snapshot_blend(result) -> dict:
    return {p.key: {"value": None if p.value is None else round(p.value, 8), "status": p.status,
                    "rule": p.rule_id, "confidence": p.confidence.label,
                    "low": None if p.low is None else round(p.low, 8),
                    "high": None if p.high is None else round(p.high, 8)}
            for p in result.properties}


def compare(name: str, snap: dict) -> None:
    path = DATA / f"{name}.json"
    if UPDATE or not path.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snap, indent=1, sort_keys=True))
        if not UPDATE:
            pytest.skip(f"golden file {path.name} created; re-run to compare")
        return
    golden = json.loads(path.read_text())
    assert set(snap) == set(golden), f"{name}: property set changed"
    for key, ref in golden.items():
        cur = snap[key]
        for field in ("status", "rule", "confidence"):
            assert cur[field] == ref[field], f"{name}/{key}/{field}: {cur[field]} != {ref[field]}"
        for field in ("value", "low", "high"):
            if ref[field] is None:
                assert cur[field] is None, f"{name}/{key}/{field}"
            else:
                assert cur[field] == pytest.approx(ref[field], rel=1e-7, abs=1e-9), f"{name}/{key}/{field}"


@pytest.mark.parametrize("blend_id", ["gasoline_pool", "diesel_pool", "vlsfo", "crude_blend"])
def test_sample_blends_golden(engine, samples, blend_id) -> None:
    compare(f"blend_{blend_id}", snapshot_blend(engine.blend(samples.blends[blend_id])))


@pytest.mark.parametrize("crude", ["light_crude", "heavy_sour_crude"])
def test_crude_cuts_golden(samples, crude) -> None:
    a = analyze_cuts(samples.materials[crude], [CutSpec.from_celsius(*c) for c in CUT_PRESETS["full_range"]])
    snap = {}
    for c in a.cuts:
        snap[f"{c.name}|yield_vol"] = {"value": round(c.yield_vol, 8), "status": "calculated", "rule": "cut",
                                      "confidence": "n/a", "low": None, "high": None}
        for p in c.properties:
            if p.value is not None:
                snap[f"{c.name}|{p.key}"] = {"value": round(p.value, 8), "status": p.status, "rule": p.rule_id,
                                            "confidence": p.confidence.label, "low": None, "high": None}
    compare(f"cuts_{crude}", snap)
