"""Mass-balance closure and data reconciliation for refinery networks.

1. **Closure** (raw data): overall refinery balance (feeds vs products, fuel,
   flare, losses and inventory change), per-node balances, element (e.g.
   sulfur) balances, with unaccounted losses/gains identified.
2. **Reconciliation**: weighted least squares
       min Σ ((x_j - m_j)/σ_j)²   s.t.   A x = 0
   with unmeasured flows eliminated by the projection method of Crowe,
   Garcia Campos & Hrymak (AIChE J. 1983): Q A_u = 0 gives the reduced
   constraints B x = 0, B = Q A_x; x̂ = m - Σ Bᵀ(BΣBᵀ)⁺ B m.
3. **Gross-error detection**: global test γ = rᵀ(BΣBᵀ)⁺ r ~ χ²(rank B) and
   measurement test on normalised adjustments (Bonferroni-corrected), plus
   observability of unmeasured flows and redundancy of measured ones.

Default measurement uncertainty (if a stream gives none): 1 % of flow (1σ),
an engineering-judgement placeholder that is reported as an assumption.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.linalg import null_space
from scipy.stats import chi2, norm

from apb.core.errors import Issue, ValidationError, error, info, warning
from apb.core.validation import balance_closure
from apb.models.material import StreamRole
from apb.refinery.network import Network, NodeType

DEFAULT_REL_STD = 0.01


@dataclass
class NodeBalance:
    node_id: str
    name: str
    inflow: float | None
    outflow: float | None
    accumulation: float
    imbalance: float | None
    closure_pct: float | None
    status: str  # closed | open | incomplete

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class BalanceReport:
    overall: dict[str, Any]
    by_role: dict[str, float]
    nodes: list[NodeBalance]
    elements: dict[str, dict[str, float]]
    issues: list[Issue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"overall": self.overall, "by_role": self.by_role, "nodes": [n.to_dict() for n in self.nodes],
                "elements": self.elements, "issues": [i.to_dict() for i in self.issues]}


def closure(network: Network, flows: dict[str, float | None] | None = None, *, tolerance_pct: float = 0.5
            ) -> BalanceReport:
    """Balance closure with measured (or supplied, e.g. reconciled) flows in kg/h."""
    issues = network.validate()
    if any(i.severity.rank >= 2 for i in issues):
        raise ValidationError("; ".join(i.message for i in issues if i.severity.rank >= 2),
                              code="NETWORK.INVALID")
    f = {s.id: s.mass_flow for s in network.streams} if flows is None else dict(flows)
    nodes = {n.id: n for n in network.nodes}
    by_role: dict[str, float] = {}
    missing_roles: set[str] = set()
    for s in network.streams:
        v = f.get(s.id)
        if v is None:
            missing_roles.add(s.role.value)
            continue
        by_role[s.role.value] = by_role.get(s.role.value, 0.0) + v

    def boundary_sum(types: tuple[NodeType, ...], incoming: bool) -> tuple[float, int]:
        tot, unknown = 0.0, 0
        for s in network.streams:
            node = nodes[s.target if incoming else s.source]
            if node.type in types:
                v = f.get(s.id)
                if v is None:
                    unknown += 1
                else:
                    tot += v
        return tot, unknown

    feeds, u1 = boundary_sum((NodeType.RECEIPT,), incoming=False)
    products, u2 = boundary_sum((NodeType.DISPATCH,), incoming=True)
    flare, u3 = boundary_sum((NodeType.FLARE,), incoming=True)
    fuel, u4 = boundary_sum((NodeType.COMBUSTION,), incoming=True)
    losses, u5 = boundary_sum((NodeType.LOSS,), incoming=True)
    util_in, u6 = boundary_sum((NodeType.UTILITY,), incoming=False)
    util_out, u7 = boundary_sum((NodeType.UTILITY,), incoming=True)
    acc = sum(n.inventory_change or 0.0 for n in network.nodes if not n.type.is_boundary)
    total_in = feeds + util_in
    total_out = products + flare + fuel + losses + util_out
    unaccounted = total_in - total_out - acc
    complete = (u1 + u2 + u3 + u4 + u5 + u6 + u7) == 0
    overall = {"feeds": feeds, "utilities_in": util_in, "products": products, "flare": flare,
               "fuel_burned": fuel, "measured_losses": losses, "utilities_out": util_out,
               "inventory_change": acc, "total_in": total_in, "total_out": total_out,
               "unaccounted": unaccounted if complete else None,
               "unaccounted_pct_of_feed": (100 * unaccounted / total_in) if complete and total_in else None,
               "closure_pct": balance_closure(total_in, total_out + acc) if complete else None,
               "complete": complete}
    if not complete:
        issues.append(info("BALANCE.INCOMPLETE", "some boundary streams are unmeasured: overall closure needs "
                                                 "reconciliation (unmeasured flows are estimated there)"))
    elif total_in > 0 and abs(unaccounted) / total_in * 100 > tolerance_pct:
        kind = "loss" if unaccounted > 0 else "gain"
        issues.append(warning("BALANCE.UNACCOUNTED",
                              f"unaccounted {kind} of {abs(unaccounted):.6g} kg/h "
                              f"({abs(unaccounted) / total_in * 100:.3f} % of receipts) exceeds the "
                              f"{tolerance_pct:g} % tolerance: check meters, tank gauging and unmetered streams"))
    node_bal: list[NodeBalance] = []
    for n in network.nodes:
        if n.type.is_boundary:
            continue
        ins = [f.get(s.id) for s in network.streams if s.target == n.id]
        outs = [f.get(s.id) for s in network.streams if s.source == n.id]
        a = n.inventory_change or 0.0
        if any(v is None for v in ins + outs):
            node_bal.append(NodeBalance(n.id, n.name, None, None, a, None, None, "incomplete"))
            continue
        fi, fo = float(sum(ins)), float(sum(outs))  # type: ignore[arg-type]
        imb = fi - fo - a
        cl = balance_closure(fi, fo + a)
        ok = abs(imb) <= tolerance_pct / 100 * max(fi, fo, 1e-12)
        node_bal.append(NodeBalance(n.id, n.name, fi, fo, a, imb, cl, "closed" if ok else "open"))
        if not ok:
            issues.append(warning("BALANCE.NODE_OPEN", f"{n.name}: imbalance {imb:.6g} kg/h "
                                                       f"(closure {cl:.3f} %)", node=n.id))
    # element balances (overall, from stream compositions)
    elements: dict[str, dict[str, float]] = {}
    comp_keys = sorted({k for s in network.streams for k in s.composition})
    for key in comp_keys:
        e_in = e_out = 0.0
        missing = 0
        for s in network.streams:
            src, tgt = nodes[s.source], nodes[s.target]
            entering = src.type in (NodeType.RECEIPT, NodeType.UTILITY)
            leaving = tgt.type.is_boundary
            if not (entering or leaving):
                continue
            v = f.get(s.id)
            c = s.composition.get(key)
            if v is None or c is None:
                if v is None or v > 0:  # a flowing (or unknown) boundary stream without data
                    missing += 1
                continue
            if entering:
                e_in += v * c / 100.0
            else:
                e_out += v * c / 100.0
        elements[key] = {"in": e_in, "out": e_out, "unaccounted": e_in - e_out,
                         "closure_pct": balance_closure(e_in, e_out) or float("nan"), "streams_missing_data": missing}
        if missing:
            issues.append(info("BALANCE.ELEMENT_DATA", f"{key}: {missing} boundary stream(s) without {key} data"))
        elif e_in > 0 and abs(e_in - e_out) / e_in * 100 > 5 * tolerance_pct:
            issues.append(warning("BALANCE.ELEMENT", f"{key} balance: in {e_in:.5g} kg/h, out {e_out:.5g} kg/h "
                                                     f"({(e_out / e_in) * 100:.2f} % closure)"))
    return BalanceReport(overall, by_role, node_bal, elements, issues)


# ============================================================================ reconciliation
@dataclass
class ReconciledVariable:
    id: str
    kind: str  # stream | inventory
    measured: bool
    measured_value: float | None
    std: float | None
    reconciled: float | None
    adjustment: float | None
    normalized_adjustment: float | None
    redundant: bool
    observable: bool
    suspect: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class ReconciliationResult:
    variables: list[ReconciledVariable]
    global_test: dict[str, Any]
    closure_after: BalanceReport
    issues: list[Issue]
    assumptions: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"variables": [v.to_dict() for v in self.variables], "global_test": self.global_test,
                "closure_after": self.closure_after.to_dict(), "issues": [i.to_dict() for i in self.issues],
                "assumptions": self.assumptions}


def reconcile(network: Network, *, default_rel_std: float = DEFAULT_REL_STD, alpha: float = 0.05
              ) -> ReconciliationResult:
    issues = network.validate()
    if any(i.severity.rank >= 2 for i in issues):
        raise ValidationError("; ".join(i.message for i in issues if i.severity.rank >= 2),
                              code="NETWORK.INVALID")
    assumptions = [f"default measurement uncertainty {default_rel_std * 100:g} % (1σ) where none given",
                   "independent, normally distributed, unbiased measurement errors",
                   "steady state except stated tank inventory changes"]
    balanced = [n for n in network.nodes if not n.type.is_boundary]
    # variables: streams, then tank inventory changes that are measured (unmeasured tanks -> unknowns)
    var_ids: list[tuple[str, str]] = [("stream", s.id) for s in network.streams]
    var_ids += [("inventory", n.id) for n in balanced if n.type == NodeType.TANK]
    nv = len(var_ids)
    a = np.zeros((len(balanced), nv))
    row = {n.id: i for i, n in enumerate(balanced)}
    for j, (kind, vid) in enumerate(var_ids):
        if kind == "stream":
            s = next(s for s in network.streams if s.id == vid)
            if s.target in row:
                a[row[s.target], j] += 1.0
            if s.source in row:
                a[row[s.source], j] -= 1.0
        else:
            a[row[vid], j] -= 1.0
    meas = np.zeros(nv, dtype=bool)
    m = np.zeros(nv)
    sig = np.zeros(nv)
    for j, (kind, vid) in enumerate(var_ids):
        if kind == "stream":
            s = next(s for s in network.streams if s.id == vid)
            if s.mass_flow is not None:
                meas[j] = True
                m[j] = s.mass_flow
                sig[j] = s.std if s.std is not None else max(default_rel_std * abs(s.mass_flow), 1e-6)
        else:
            n = network.node(vid)
            if n.inventory_change is not None:
                meas[j] = True
                m[j] = n.inventory_change
                sig[j] = n.inventory_std if n.inventory_std is not None else max(default_rel_std * abs(m[j]), 1.0)
    ax, au = a[:, meas], a[:, ~meas]
    mx, sx = m[meas], sig[meas]
    # projection eliminating unmeasured variables
    q = null_space(au.T).T if au.shape[1] > 0 else np.eye(a.shape[0])
    b = q @ ax if q.size else np.zeros((0, ax.shape[1]))
    cov = np.diag(sx**2)
    xhat = mx.copy()
    w = np.zeros((len(mx), len(mx)))
    gamma = 0.0
    dof = 0
    if b.shape[0] > 0:
        r = b @ mx
        v = b @ cov @ b.T
        v_pinv = np.linalg.pinv(v, rcond=1e-12)
        dof = int(np.linalg.matrix_rank(b, tol=1e-9))
        xhat = mx - cov @ b.T @ v_pinv @ r
        w = cov @ b.T @ v_pinv @ b @ cov
        gamma = float(r @ v_pinv @ r)
    redundant = np.linalg.norm(b, axis=0) > 1e-9 if b.shape[0] else np.zeros(len(mx), dtype=bool)
    # unmeasured estimates
    uhat = np.full(au.shape[1], np.nan)
    observable = np.ones(au.shape[1], dtype=bool)
    if au.shape[1] > 0:
        sol, *_ = np.linalg.lstsq(au, -ax @ xhat, rcond=None)
        uhat = sol
        ns = null_space(au)
        if ns.size:
            observable = np.all(np.abs(ns) < 1e-9, axis=1)
        for k in np.where(~observable)[0]:
            uhat[k] = np.nan
    crit_global = float(chi2.ppf(1 - alpha, dof)) if dof > 0 else None
    p_value = float(1 - chi2.cdf(gamma, dof)) if dof > 0 else None
    n_red = int(redundant.sum())
    z_crit = float(norm.ppf(1 - alpha / (2 * max(n_red, 1))))  # Bonferroni-corrected two-sided
    variables: list[ReconciledVariable] = []
    mi = ui = 0
    for j, (kind, vid) in enumerate(var_ids):
        if meas[j]:
            adj = float(xhat[mi] - mx[mi])
            den = math.sqrt(w[mi, mi]) if w[mi, mi] > 1e-18 else None
            z = None if den is None else abs(adj) / den
            suspect = bool(z is not None and z > z_crit)
            variables.append(ReconciledVariable(vid, kind, True, float(mx[mi]), float(sx[mi]), float(xhat[mi]), adj,
                                                z, bool(redundant[mi]), True, suspect))
            mi += 1
        else:
            val = None if math.isnan(uhat[ui]) else float(uhat[ui])
            variables.append(ReconciledVariable(vid, kind, False, None, None, val, None, None, False,
                                                bool(observable[ui])))
            ui += 1
    if dof > 0 and crit_global is not None and gamma > crit_global:
        issues.append(warning("RECON.GROSS_ERROR",
                              f"global test failed: γ = {gamma:.3g} > χ²({dof}, {1 - alpha:.2f}) = {crit_global:.3g}"
                              " - gross error(s) likely; see suspect measurements"))
    for v in variables:
        if v.suspect:
            issues.append(warning("RECON.SUSPECT", f"{v.kind} '{v.id}': normalised adjustment "
                                                   f"{v.normalized_adjustment:.2f} > {z_crit:.2f}", variable=v.id))
        if not v.observable:
            issues.append(warning("RECON.UNOBSERVABLE", f"unmeasured {v.kind} '{v.id}' cannot be determined from the "
                                                        "measurements (add a meter)", variable=v.id))
        if v.measured and not v.redundant:
            issues.append(info("RECON.NON_REDUNDANT", f"{v.kind} '{v.id}' is not redundant: it cannot be checked "
                                                      "and is not adjusted", variable=v.id))
        if v.reconciled is not None and v.reconciled < -1e-6 and v.kind == "stream":
            issues.append(error("RECON.NEGATIVE", f"stream '{v.id}' reconciles to a negative flow "
                                                  f"({v.reconciled:.4g}) - inconsistent data or wrong topology"))
    if dof == 0:
        issues.append(info("RECON.NO_REDUNDANCY", "no redundancy: measurements cannot be reconciled or tested"))
    flows = {v.id: v.reconciled for v in variables if v.kind == "stream"}
    # re-run closure with reconciled flows and reconciled tank changes
    tank_changes = {v.id: v.reconciled for v in variables if v.kind == "inventory"}
    saved = {n.id: n.inventory_change for n in network.nodes}
    try:
        for n in network.nodes:
            if n.id in tank_changes and tank_changes[n.id] is not None:
                n.inventory_change = tank_changes[n.id]
        after = closure(network, flows)
    finally:
        for n in network.nodes:
            n.inventory_change = saved[n.id]
    return ReconciliationResult(variables, {"gamma": gamma, "dof": dof, "critical": crit_global,
                                            "p_value": p_value, "alpha": alpha,
                                            "passed": None if dof == 0 else gamma <= (crit_global or 0),
                                            "z_critical": z_crit}, after, issues, assumptions)


__all__ = ["BalanceReport", "NodeBalance", "ReconciliationResult", "StreamRole", "closure", "reconcile"]
