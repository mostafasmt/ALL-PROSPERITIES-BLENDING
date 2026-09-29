"""Loader for the packaged illustrative sample dataset (NOT measured data)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from typing import Any

from apb.blending.engine import BlendComponent, BlendRecipe
from apb.io.serialization import material_from_dict
from apb.models.material import Material, StreamRole
from apb.properties.registry import PropertyRegistry
from apb.refinery.network import Network, Node, NodeType, Stream


@dataclass
class SampleSet:
    materials: dict[str, Material]
    blends: dict[str, BlendRecipe]
    blend_specs: dict[str, str | None]
    network: Network
    raw: dict[str, Any]


def raw_samples() -> dict[str, Any]:
    return json.loads(resources.files("apb.data").joinpath("samples.json").read_text(encoding="utf-8"))


def network_from_dict(d: dict[str, Any]) -> Network:
    nodes = [Node(n["id"], n.get("name", n["id"]), NodeType(n["type"]), n.get("inventory_change"),
                  n.get("inventory_std")) for n in d["nodes"]]
    streams = [Stream(s["id"], s.get("name", s["id"]), s["source"], s["target"],
                      StreamRole(s.get("role", "intermediate")), s.get("mass_flow"), s.get("std"),
                      s.get("material_id"), dict(s.get("composition") or {}))
               for s in d["streams"]]
    return Network(nodes, streams, d.get("name", "network"))


def load_samples(registry: PropertyRegistry) -> SampleSet:
    raw = raw_samples()
    materials: dict[str, Material] = {}
    for md in raw["materials"]:
        m, _ = material_from_dict(md, registry)
        materials[m.id] = m
    blends: dict[str, BlendRecipe] = {}
    specs: dict[str, str | None] = {}
    for b in raw["blends"]:
        comps = [BlendComponent(materials[c["material"]], c["amount"], c["unit"]) for c in b["components"]]
        blends[b["id"]] = BlendRecipe(b["id"], b["name"], comps)
        specs[b["id"]] = b.get("spec")
    return SampleSet(materials, blends, specs, network_from_dict(raw["network"]), raw)
