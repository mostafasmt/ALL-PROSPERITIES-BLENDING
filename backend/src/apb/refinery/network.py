"""Refinery material-flow network: nodes (boundaries, units, tanks, headers) and streams.

Boundary nodes represent the environment (receipts, dispatch terminals, flare,
combustion, losses) and are not balanced. All other nodes must satisfy
Σ in - Σ out - accumulation = 0.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from apb.core.errors import Issue, ValidationError, error, warning
from apb.models.material import StreamRole


class NodeType(str, Enum):
    RECEIPT = "receipt"  # refinery entrance (crude/feed receipt)
    DISPATCH = "dispatch"  # refinery exit (product terminal, pipeline)
    UNIT = "unit"  # process unit
    TANK = "tank"  # storage (inventory change allowed)
    BLENDER = "blender"
    MIXER = "mixer"
    SPLITTER = "splitter"
    HEADER = "header"  # e.g. fuel-gas or hydrogen header
    FLARE = "flare"  # sink
    COMBUSTION = "combustion"  # sink: fuel burned in furnaces/boilers
    LOSS = "loss"  # sink: measured/estimated losses
    UTILITY = "utility"  # source/sink of utilities (steam, water, air)

    @property
    def is_boundary(self) -> bool:
        return self in (NodeType.RECEIPT, NodeType.DISPATCH, NodeType.FLARE, NodeType.COMBUSTION, NodeType.LOSS,
                        NodeType.UTILITY)


@dataclass
class Node:
    id: str
    name: str
    type: NodeType
    inventory_change: float | None = None  # kg/h accumulation (tanks); None = not measured
    inventory_std: float | None = None


@dataclass
class Stream:
    id: str
    name: str
    source: str
    target: str
    role: StreamRole = StreamRole.INTERMEDIATE
    mass_flow: float | None = None  # kg/h; None = unmeasured
    std: float | None = None  # kg/h (1 sigma); None -> default relative uncertainty
    material_id: str | None = None
    composition: dict[str, float] = field(default_factory=dict)  # e.g. {"sulfur": wt%}

    @property
    def measured(self) -> bool:
        return self.mass_flow is not None


@dataclass
class Network:
    nodes: list[Node]
    streams: list[Stream]
    name: str = "refinery"

    def node(self, node_id: str) -> Node:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise ValidationError(f"unknown node '{node_id}'")

    def validate(self) -> list[Issue]:
        issues: list[Issue] = []
        ids = [n.id for n in self.nodes]
        if len(set(ids)) != len(ids):
            issues.append(error("NETWORK.DUPLICATE_NODE", "duplicate node ids"))
        sids = [s.id for s in self.streams]
        if len(set(sids)) != len(sids):
            issues.append(error("NETWORK.DUPLICATE_STREAM", "duplicate stream ids"))
        node_ids = set(ids)
        for s in self.streams:
            for end in (s.source, s.target):
                if end not in node_ids:
                    issues.append(error("NETWORK.DANGLING", f"stream '{s.id}' references unknown node '{end}'"))
            if s.source == s.target:
                issues.append(error("NETWORK.SELF_LOOP", f"stream '{s.id}' starts and ends at the same node"))
            if s.mass_flow is not None and (not math.isfinite(s.mass_flow) or s.mass_flow < 0):
                issues.append(error("NETWORK.NEGATIVE_FLOW", f"stream '{s.id}' has a negative or invalid flow"))
            if s.std is not None and s.std <= 0:
                issues.append(error("NETWORK.BAD_STD", f"stream '{s.id}': standard uncertainty must be positive"))
            for k, v in s.composition.items():
                if not (0.0 <= v <= 100.0):
                    issues.append(error("NETWORK.BAD_COMPOSITION", f"stream '{s.id}': {k} = {v} outside 0-100 wt%"))
        by_id = {n.id: n for n in self.nodes}
        for n in self.nodes:
            ins = [s for s in self.streams if s.target == n.id]
            outs = [s for s in self.streams if s.source == n.id]
            if not ins and not outs:
                issues.append(warning("NETWORK.ISOLATED", f"node '{n.id}' has no streams"))
            if n.type == NodeType.RECEIPT and ins:
                issues.append(error("NETWORK.RECEIPT_INFLOW", f"receipt node '{n.id}' cannot have inflows"))
            if n.type in (NodeType.DISPATCH, NodeType.FLARE, NodeType.COMBUSTION, NodeType.LOSS) and outs:
                issues.append(error("NETWORK.SINK_OUTFLOW", f"sink node '{n.id}' cannot have outflows"))
            if n.inventory_change is not None and n.type != NodeType.TANK and not n.type.is_boundary:
                issues.append(warning("NETWORK.ACCUMULATION", f"node '{n.id}' ({n.type.value}) has an inventory change;"
                                                              " only tanks normally accumulate"))
        for s in self.streams:
            src, tgt = by_id.get(s.source), by_id.get(s.target)
            if src and tgt and src.type == NodeType.RECEIPT and s.role not in (StreamRole.FEED, StreamRole.UTILITY):
                issues.append(warning("NETWORK.ROLE", f"stream '{s.id}' leaves a receipt node but role is "
                                                      f"'{s.role.value}' (expected 'feed')"))
        return issues

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name,
                "nodes": [{"id": n.id, "name": n.name, "type": n.type.value, "inventory_change": n.inventory_change,
                           "inventory_std": n.inventory_std} for n in self.nodes],
                "streams": [{"id": s.id, "name": s.name, "source": s.source, "target": s.target,
                             "role": s.role.value, "mass_flow": s.mass_flow, "std": s.std,
                             "material_id": s.material_id, "composition": s.composition} for s in self.streams]}
