"""Build the built-in material catalog packs in src/apb/data/catalog/.

    python scripts/build_catalog.py

* 10_compounds.json   - curated pure compounds (scripts/catalog_sources/compounds.py) with properties from the
                        chemicals / thermo data sources (method and source recorded per value)
* 20..50_*.json       - generic templates (scripts/catalog_sources/templates.py); mixtures defined by
                        composition get their properties calculated from the compounds by the blend engine

The output is deterministic for given library versions, which are recorded in each pack header. Re-run after
changing a source list or upgrading ``chemicals``/``thermo`` and review the diff.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from catalog_sources.compounds import COMPOUNDS  # noqa: E402
from catalog_sources.templates import ALL, TEMPLATE_SOURCE  # noqa: E402

from apb import ENGINE_VERSION  # noqa: E402
from apb.catalog import compounds as compound_db  # noqa: E402
from apb.catalog.entry import CatalogEntry  # noqa: E402
from apb.catalog.registry import Catalog  # noqa: E402
from apb.core.provenance import Confidence, DataQuality  # noqa: E402
from apb.correlations.registry import apply_estimates, estimate_missing  # noqa: E402
from apb.properties import default_registry  # noqa: E402

OUT = HERE.parent / "src" / "apb" / "data" / "catalog"


def _clean(d: dict) -> dict:
    d = dict(d)
    d.pop("issues", None)
    return d


def _dump(pack: dict) -> str:
    """One material per line: compact, yet reviewable as a line diff."""
    head = {k: v for k, v in pack.items() if k != "materials"}
    lines = [json.dumps(m, ensure_ascii=False, separators=(",", ":")) for m in pack["materials"]]
    body = ",\n".join(lines)
    return json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "materials": [\n' + body + "\n]}\n"


# Properties the petroleum templates get from correlations when they do not state a typical value themselves.
TEMPLATE_ESTIMATES = {"molecular_weight", "hhv", "lhv", "watson_k", "specific_gravity", "api_gravity", "density",
                      "critical_temperature", "critical_pressure", "acentric_factor"}
NON_PETROLEUM = {"water", "produced_water", "process_water", "sour_water", "caustic", "amine", "acid", "catalyst",
                 "additive", "solvent_chemical"}


def estimate_template(entry: CatalogEntry) -> int:
    """Fill typical MW / heating values / critical constants of a petroleum template from its own typical values.

    The inputs are typical values, so every estimate is labelled ``estimated`` / ``low`` (never better than the
    template it comes from) and its uncertainty is at least 3 % of the value.
    """
    m = entry.material
    if not entry.template or m.composition or entry.product_type in NON_PETROLEUM or m.phase.value == "gas":
        return 0
    ests = [replace(e, quality=DataQuality.ESTIMATED, confidence=Confidence.LOW,
                    std=max(e.std or 0.0, 0.03 * abs(e.value)),
                    notes=(*e.notes, "estimated from the template's typical values"))
            for e in estimate_missing(m, targets=TEMPLATE_ESTIMATES)]
    return apply_estimates(m, ests)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    reg = default_registry()
    versions = compound_db.library_versions()
    t0 = time.time()
    entries = []
    for spec in COMPOUNDS:
        e = compound_db.build_entry(spec["cas"], reg, entry_id=spec["id"], name=spec.get("name"), family=spec.get("family"),
                          product_type=spec.get("product_type"), refinery_sections=spec.get("sections", ()),
                          tags=spec.get("tags", ()), liquefied=spec.get("liquefied", False),
                          overrides=spec.get("overrides"), synonyms=spec.get("synonyms", ()), origin="builtin",
                          ron_mon=spec.get("ron_mon"), cetane=spec.get("cetane"))
        for i in e.issues:
            if i.severity.rank >= 1:
                print(f"  {e.id}: {i.code} {i.message}")
        entries.append(e)
    header = {"generated_by": "scripts/build_catalog.py", "engine_version": ENGINE_VERSION, **versions}
    compounds_pack = {
        "pack": {"id": "apb_compounds", "name": "Pure compounds (chemicals / thermo data)", "version": "1",
                 "resolved": True, **header,
                 "description": "Curated refinery-relevant compounds; every value carries its data source and method. "
                                "Any other compound can be added at run time from the compound database."},
        "materials": [_clean(e.to_dict()) for e in entries],
    }
    (OUT / "10_compounds.json").write_text(_dump(compounds_pack), encoding="utf-8")
    print(f"wrote {len(entries)} compounds in {time.time() - t0:.1f} s")

    cat = Catalog(reg)
    cat.load_pack(compounds_pack, origin="builtin", source="10_compounds.json", resolve=False)
    for fname, (pack_id, title, templates) in ALL.items():
        doc = {"pack": {"id": pack_id, "name": title, "version": "1"},
               "defaults": {"quality": "estimated", "confidence": "low",
                            "source": {"kind": "literature", "reference": TEMPLATE_SOURCE}},
               "materials": templates}
        info = cat.load_pack(doc, origin="builtin", source=fname)
        out_entries = [e for e in cat if e.pack == pack_id]
        added = sum(estimate_template(e) for e in out_entries)
        if added:
            print(f"  {pack_id}: {added} template values estimated by correlation")
        for e in out_entries:
            for i in e.issues:
                if i.severity.rank >= 1:
                    print(f"  {e.id}: {i.code} {i.message}")
        pack = {"pack": {"id": pack_id, "name": title, "version": "1", "resolved": True, **header,
                         "description": "Generic templates: typical values (estimated, low confidence) with the typical "
                                        "range as uncertainty; replace with measured data."},
                "materials": [_clean(e.to_dict()) for e in out_entries]}
        (OUT / fname).write_text(_dump(pack), encoding="utf-8")
        print(f"wrote {info.count} templates to {fname}")
    for i in cat.issues:
        print("  CATALOG:", i.code, i.message)


if __name__ == "__main__":
    main()
