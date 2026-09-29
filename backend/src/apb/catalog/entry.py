"""Catalog entry: a material plus the metadata used to find, filter and trust it.

A catalog entry wraps an ordinary :class:`~apb.models.material.Material` (so every entry can be blended,
characterised or reacted directly) and adds identification (CAS, formula, synonyms), classification
(product type, chemical family, refinery sections), and where it came from (``origin``, data pack,
references, whether it is a *generic template* of typical values or a specific material).

The JSON form is a material document (see :mod:`apb.io.serialization`) with these extra top-level keys,
so a catalog entry can be imported into a project, and a project material can be published to the
catalog, without conversion.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from apb.core.errors import Issue, ValidationError
from apb.io.serialization import material_from_dict, material_to_dict
from apb.models.material import Material
from apb.properties.registry import PropertyRegistry

ORIGINS = ("builtin", "compound_db", "sample", "plugin", "user", "import", "assay")
CATALOG_KEYS = ("origin", "product_type", "family", "refinery_sections", "cas", "formula", "synonyms",
                "template", "notes", "references", "pack", "version")
_CAS = re.compile(r"^\d{2,7}-\d{2}-\d$")


def valid_cas(cas: str) -> bool:
    """CAS registry number format and check digit."""
    if not _CAS.match(cas):
        return False
    digits = cas.replace("-", "")
    body, check = digits[:-1], int(digits[-1])
    return sum((i + 1) * int(d) for i, d in enumerate(reversed(body))) % 10 == check


@dataclass
class CatalogEntry:
    material: Material
    origin: str = "builtin"
    product_type: str | None = None
    family: str | None = None
    refinery_sections: tuple[str, ...] = ()
    cas: str | None = None
    formula: str | None = None
    synonyms: tuple[str, ...] = ()
    template: bool = False  # generic typical values (e.g. "Kerosene, typical"), not a specific material
    notes: str = ""
    references: tuple[str, ...] = ()
    pack: str = ""  # data pack or plugin that supplied the entry
    version: int = 1
    issues: list[Issue] = field(default_factory=list)  # load-time issues (validation warnings)

    @property
    def id(self) -> str:
        return self.material.id

    @property
    def name(self) -> str:
        return self.material.name

    def search_text(self) -> str:
        m = self.material
        parts = [m.id, m.name, m.category.value, m.phase.value, m.description, self.product_type or "",
                 self.family or "", self.cas or "", self.formula or "", *self.synonyms, *m.tags,
                 *self.refinery_sections]
        return " ".join(p for p in parts if p).lower()

    def to_dict(self) -> dict[str, Any]:
        d = material_to_dict(self.material)
        d.update({"origin": self.origin, "product_type": self.product_type, "family": self.family,
                  "refinery_sections": list(self.refinery_sections), "cas": self.cas, "formula": self.formula,
                  "synonyms": list(self.synonyms), "template": self.template, "notes": self.notes,
                  "references": list(self.references), "pack": self.pack, "version": self.version})
        return d

    def summary(self) -> dict[str, Any]:
        m = self.material
        return {"id": m.id, "name": m.name, "category": m.category.value, "phase": m.phase.value,
                "product_type": self.product_type, "family": self.family, "cas": self.cas, "formula": self.formula,
                "origin": self.origin, "template": self.template, "tags": list(m.tags),
                "refinery_sections": list(self.refinery_sections), "has_distillation": bool(m.distillation),
                "has_composition": bool(m.composition), "property_count": len(m.properties.ids())}

    @staticmethod
    def from_dict(d: dict[str, Any], registry: PropertyRegistry, *, origin: str | None = None, pack: str = "",
                  defaults: dict[str, Any] | None = None) -> CatalogEntry:
        """Build an entry from its JSON form. ``defaults`` (pack level) fill property quality/confidence/source."""
        doc = copy.deepcopy(d)
        if defaults:
            for p in doc.get("properties", []):
                for k in ("quality", "confidence", "source"):
                    if k in defaults and k not in p:
                        p[k] = copy.deepcopy(defaults[k])
            for c in doc.get("distillation", []):
                for k in ("quality", "source"):
                    if k in defaults and k not in c:
                        c[k] = copy.deepcopy(defaults[k])
        material, issues = material_from_dict(doc, registry)
        org = origin or doc.get("origin") or "builtin"
        if org not in ORIGINS:
            raise ValidationError(f"catalog entry '{material.id}': unknown origin '{org}'")
        cas = _clean_opt(doc.get("cas"))
        if cas is not None and not valid_cas(cas):
            raise ValidationError(f"catalog entry '{material.id}': invalid CAS number '{cas}'",
                                  code="CATALOG.BAD_CAS")
        return CatalogEntry(
            material, org, _clean_opt(doc.get("product_type")), _clean_opt(doc.get("family")),
            tuple(str(s) for s in doc.get("refinery_sections") or ()), cas, _clean_opt(doc.get("formula")),
            tuple(str(s)[:128] for s in doc.get("synonyms") or ()), bool(doc.get("template", False)),
            str(doc.get("notes") or "")[:4000], tuple(str(r)[:500] for r in doc.get("references") or ()),
            pack or str(doc.get("pack") or ""), int(doc.get("version") or 1), issues)


def _clean_opt(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s[:128] or None
