"""In-memory material catalog: data packs, composition resolution and search.

Data packs are JSON files::

    {"pack": {"id": "my_site", "name": "Site materials", "version": "3", "description": "..."},
     "defaults": {"quality": "estimated", "confidence": "low", "source": {"kind": "literature", ...}},
     "materials": [ <catalog entry>, ... ]}

Built-in packs live in ``apb/data/catalog``; more packs can be added from directories listed in the
``APB_CATALOG_PATH`` environment variable or by plugins (:mod:`apb.plugins`) - no engine code changes.

An entry with a ``composition`` (and ``compute_from_composition: true``, the default when it has no
explicit properties for a property) gets its missing properties calculated by the blend engine from its
components, which must be catalog entries themselves. Explicit values in the entry always win.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from apb.blending.engine import BlendComponent, BlendEngine, BlendOptions, BlendRecipe
from apb.catalog.entry import CatalogEntry
from apb.catalog.taxonomy import Vocabulary, default_vocabularies
from apb.core.errors import APBError, Issue, NotFoundError, ValidationError, info, warning
from apb.core.provenance import Conditions, PropertyValue, Source
from apb.properties.registry import PropertyRegistry

MAX_PACK_BYTES = 50 * 1024 * 1024
_BASIS_UNIT = {"mass": "wt%", "mole": "mol%", "volume": "vol%"}


@dataclass
class PackInfo:
    id: str
    name: str
    version: str
    description: str
    origin: str
    source: str  # file path or plugin module
    count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Catalog:
    registry: PropertyRegistry
    engine: BlendEngine | None = None
    vocabularies: dict[str, Vocabulary] = field(default_factory=default_vocabularies)
    entries: dict[str, CatalogEntry] = field(default_factory=dict)
    packs: dict[str, PackInfo] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.engine is None:
            self.engine = BlendEngine(self.registry)

    # ------------------------------------------------------------------ registration
    def add(self, entry: CatalogEntry, *, replace: bool = False) -> None:
        if entry.id in self.entries and not replace:
            raise ValidationError(f"catalog entry '{entry.id}' already exists (pack "
                                  f"'{self.entries[entry.id].pack or self.entries[entry.id].origin}')",
                                  code="CATALOG.DUPLICATE", entry=entry.id)
        self.entries[entry.id] = entry

    def get(self, entry_id: str) -> CatalogEntry:
        try:
            return self.entries[entry_id]
        except KeyError:
            raise NotFoundError(f"catalog entry '{entry_id}' not found", code="CATALOG.UNKNOWN") from None

    def by_cas(self, cas: str) -> CatalogEntry | None:
        """The entry for a CAS number (the 15 °C / 1 atm form in preference to a liquefied variant)."""
        hits = [e for e in self.entries.values() if e.cas == cas]
        hits.sort(key=lambda e: ("liquefied" in e.material.tags, e.origin != "builtin"))
        return hits[0] if hits else None

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self) -> Iterator[CatalogEntry]:
        return iter(self.entries.values())

    # ------------------------------------------------------------------ packs
    def load_pack(self, doc: dict[str, Any], *, origin: str = "builtin", source: str = "",
                  replace: bool = False, resolve: bool = True) -> PackInfo:
        meta = doc.get("pack") or {}
        pack_id = str(meta.get("id") or Path(source).stem or "pack")
        if pack_id in self.packs and not replace:
            raise ValidationError(f"catalog pack '{pack_id}' is already loaded", code="CATALOG.PACK_DUPLICATE")
        defaults = doc.get("defaults") or {}
        loaded: list[CatalogEntry] = []
        for raw in doc.get("materials") or []:
            try:
                e = CatalogEntry.from_dict(raw, self.registry, origin=raw.get("origin") or origin, pack=pack_id,
                                           defaults=defaults)
                self.add(e, replace=replace)
                loaded.append(e)
            except APBError as exc:
                self.issues.append(warning("CATALOG.ENTRY_REJECTED",
                                           f"pack '{pack_id}': entry '{raw.get('id')}' rejected: {exc}",
                                           pack=pack_id, entry=raw.get("id")))
        info_ = PackInfo(pack_id, str(meta.get("name") or pack_id), str(meta.get("version") or "1"),
                         str(meta.get("description") or ""), origin, source, len(loaded))
        self.packs[pack_id] = info_
        if resolve:
            self.resolve_compositions(e for e in loaded if _computable(e))
        return info_

    def load_file(self, path: str | Path, *, origin: str = "plugin", replace: bool = False) -> PackInfo:
        p = Path(path)
        if p.stat().st_size > MAX_PACK_BYTES:
            raise ValidationError(f"catalog pack {p} exceeds {MAX_PACK_BYTES // 2**20} MB")
        doc = json.loads(p.read_text(encoding="utf-8"))
        return self.load_pack(doc, origin=origin, source=str(p), replace=replace)

    def load_directory(self, directory: str | Path, *, origin: str = "plugin") -> list[PackInfo]:
        out = []
        for p in sorted(Path(directory).glob("*.json")):
            try:
                out.append(self.load_file(p, origin=origin))
            except (APBError, OSError, json.JSONDecodeError) as exc:
                self.issues.append(warning("CATALOG.PACK_REJECTED", f"catalog pack {p} not loaded: {exc}"))
        return out

    def load_builtin(self, *, include_samples: bool = True) -> None:
        base = resources.files("apb.data") / "catalog"
        unresolved: list[CatalogEntry] = []
        for name in sorted(n.name for n in base.iterdir() if n.name.endswith(".json")):
            doc = json.loads((base / name).read_text(encoding="utf-8"))
            info_ = self.load_pack(doc, origin="builtin", source=f"apb/data/catalog/{name}", resolve=False)
            if not (doc.get("pack") or {}).get("resolved"):  # generated packs are resolved at build time
                unresolved += [e for e in self.entries.values() if e.pack == info_.id and _computable(e)]
        self.resolve_compositions(unresolved)
        if include_samples:
            self._load_samples()

    def load_env_paths(self, env: dict[str, str] | None = None) -> list[PackInfo]:
        """Load every pack in the directories listed in APB_CATALOG_PATH (os.pathsep-separated)."""
        raw = (env if env is not None else os.environ).get("APB_CATALOG_PATH", "")
        out: list[PackInfo] = []
        for d in (x for x in raw.split(os.pathsep) if x.strip()):
            if Path(d).is_dir():
                out.extend(self.load_directory(d))
            else:
                self.issues.append(warning("CATALOG.PATH_MISSING", f"APB_CATALOG_PATH entry '{d}' is not a directory"))
        return out

    def _load_samples(self) -> None:
        from apb.samples import raw_samples
        mats = raw_samples().get("materials", [])
        for raw in mats:
            d = dict(raw)
            d.setdefault("tags", [])
            d["tags"] = [*d["tags"], "illustrative"]
            try:
                e = CatalogEntry.from_dict(d, self.registry, origin="sample", pack="samples")
            except APBError as exc:  # pragma: no cover - samples are generated and tested
                self.issues.append(warning("CATALOG.ENTRY_REJECTED", f"sample '{raw.get('id')}': {exc}"))
                continue
            e.notes = "Illustrative sample data - NOT measured."
            key = f"sample-{e.id}"
            e.material.id = key
            if key not in self.entries:
                self.add(e)
        self.packs["samples"] = PackInfo("samples", "Illustrative samples", "1",
                                         "Sample materials used by the demo project (not measured)", "sample",
                                         "apb/data/samples.json", len(mats))

    # ------------------------------------------------------------------ compositions
    def resolve_compositions(self, entries: Iterable[CatalogEntry]) -> None:
        pending = list(entries)
        for _ in range(len(pending) + 1):  # components may themselves be mixtures: resolve in dependency order
            if not pending:
                return
            progress = []
            for e in pending:
                deps = [c for c in e.material.composition if c in self.entries]
                if any(d in (p.id for p in pending if p is not e) for d in deps):
                    continue
                self.compute_from_composition(e)
                progress.append(e)
            if not progress:
                break
            pending = [e for e in pending if e not in progress]
        for e in pending:
            e.issues.append(warning("CATALOG.COMPOSITION_CYCLE", f"{e.name}: circular composition reference"))

    def compute_from_composition(self, entry: CatalogEntry, *, overwrite: bool = False) -> list[Issue]:
        """Fill the entry's missing properties by blending its catalog components (explicit values win)."""
        m = entry.material
        issues: list[Issue] = []
        missing = [c for c in m.composition if c not in self.entries]
        if missing:
            issues.append(warning("CATALOG.COMPONENT_UNKNOWN",
                                  f"{m.name}: composition refers to unknown catalog entries: {', '.join(missing)}",
                                  missing=missing))
            entry.issues.extend(issues)
            return issues
        unit = _BASIS_UNIT[m.composition_basis]
        comps = [BlendComponent(self.entries[c].material, amt, unit) for c, amt in m.composition.items() if amt > 0]
        total = sum(m.composition.values())
        if abs(total - 100.0) > 0.5:
            issues.append(warning("CATALOG.COMPOSITION_NORMALISED",
                                  f"{m.name}: composition sums to {total:.4g} %; normalised to 100 %"))
        try:
            assert self.engine is not None
            res = self.engine.blend(BlendRecipe(m.id, m.name, comps),
                                    BlendOptions(normalize=True, blend_distillation=True))
        except APBError as exc:
            issues.append(warning("CATALOG.COMPOSITION_FAILED", f"{m.name}: properties not computed: {exc}"))
            entry.issues.extend(issues)
            return issues
        explicit = set(m.properties.ids())
        added = 0
        for r in res.properties:
            if r.value is None or r.status not in ("calculated", "measured"):
                continue
            if r.property_id in explicit and not overwrite:
                continue
            src = Source("calculation", reference=f"calculated from composition ({m.composition_basis} basis): "
                                                  f"{r.rule_name}", method=r.rule_id,
                         detail=", ".join(f"{c} {a:g} {unit}" for c, a in m.composition.items()))
            m.properties.add(PropertyValue(r.property_id, r.value, r.unit, r.quality, r.confidence, r.uncertainty,
                                           src, Conditions(r.temperature), r.rule_id, trace=r.trace))
            added += 1
        if res.tbp is not None and not m.distillation:
            m.distillation.append(res.tbp)
        issues.append(info("CATALOG.COMPOSITION_RESOLVED",
                           f"{m.name}: {added} properties calculated from {len(comps)} components"))
        entry.issues.extend(issues)
        return issues

    # ------------------------------------------------------------------ search (in-memory)
    def search(self, q: str | None = None, **filters: Any) -> list[CatalogEntry]:
        """Filter entries: q (text), category, phase, product_type, family, origin, section, tag,
        has_property, and property ranges ``prop=(pid, min, max)`` in canonical units."""
        out = []
        terms = [t for t in (q or "").lower().split() if t]
        prop = filters.get("prop")
        for e in self.entries.values():
            text = e.search_text()
            if terms and not all(t in text for t in terms):
                continue
            m = e.material
            if ((filters.get("category") and m.category.value != filters["category"])
                    or (filters.get("phase") and m.phase.value != filters["phase"])
                    or (filters.get("product_type") and e.product_type != filters["product_type"])
                    or (filters.get("family") and e.family != filters["family"])
                    or (filters.get("origin") and e.origin != filters["origin"])
                    or (filters.get("section") and filters["section"] not in e.refinery_sections)
                    or (filters.get("tag") and filters["tag"] not in m.tags)
                    or (filters.get("has_property") and not m.properties.has(filters["has_property"]))):
                continue
            if prop:
                pid, lo, hi = prop
                vals = [pv.value for pv in m.properties.all(pid)]
                if not vals or not any((lo is None or v >= lo) and (hi is None or v <= hi) for v in vals):
                    continue
            out.append(e)
        phrase = " ".join(terms)

        def rank(e: CatalogEntry) -> tuple[int, str]:  # exact id/name, name prefix, word prefix, other matches
            name = e.name.lower()
            if not phrase:
                return 0, name
            if phrase in (e.id.lower(), name):
                return 0, name
            if name.startswith(phrase):
                return 1, name
            return (2 if f" {phrase}" in f" {name}" else 3), name

        return sorted(out, key=rank)


def _computable(e: CatalogEntry) -> bool:
    """Entries whose composition should be used to calculate missing properties (not informational-only)."""
    return bool(e.material.composition) and e.material.metadata.get("compute_from_composition", True) is not False
