"""Shared fixtures for the APB test suite."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from apb.blending.engine import BlendEngine
from apb.distillation.curves import DistillationCurve
from apb.models.material import Material, MaterialCategory, Phase, make_value
from apb.properties import default_registry
from apb.properties.registry import PropertyRegistry
from apb.samples import SampleSet, load_samples


@pytest.fixture(scope="session")
def registry() -> PropertyRegistry:
    return default_registry()


@pytest.fixture(scope="session")
def engine(registry: PropertyRegistry) -> BlendEngine:
    return BlendEngine(registry)


@pytest.fixture(scope="session")
def samples(registry: PropertyRegistry) -> SampleSet:
    return load_samples(registry)


MaterialFactory = Callable[..., Material]


@pytest.fixture
def make_material(registry: PropertyRegistry) -> MaterialFactory:
    """make_material('id', [('density', 835, 'kg/m3', {'temperature': 15}), ...], curves=[...])"""

    def factory(mid: str, props: list[tuple[Any, ...]], curves: list[DistillationCurve] | None = None,
                category: MaterialCategory = MaterialCategory.BLENDSTOCK, phase: Phase = Phase.LIQUID,
                **kw: Any) -> Material:
        m = Material(mid, kw.pop("name", mid), category, phase, **kw)
        for p in props:
            opts = p[3] if len(p) > 3 else {}
            if "temperature" in opts and "temperature_unit" not in opts:
                opts = {**opts, "temperature_unit": "degC"}
            pv, _ = make_value(registry, p[0], p[1], p[2], **opts)
            m.properties.add(pv)
        m.distillation.extend(curves or [])
        return m

    return factory
