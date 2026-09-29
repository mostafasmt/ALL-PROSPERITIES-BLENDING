"""Controlled vocabularies used to organise and filter the material catalog.

The vocabularies are registries, not closed enums: plugins and data packs may add product types, refinery
sections and chemical families (see :mod:`apb.plugins`). A catalog entry that uses a term not registered
here is still accepted; the term simply has no curated label until it is registered.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Term:
    id: str
    label: str
    group: str = ""  # optional grouping for the UI (e.g. "fuels", "gases")
    description: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "label": self.label, "group": self.group, "description": self.description}


@dataclass
class Vocabulary:
    name: str
    _terms: dict[str, Term] = field(default_factory=dict)

    def register(self, term: Term, *, replace: bool = False) -> None:
        if term.id in self._terms and not replace:
            return  # idempotent: the first registration wins unless replace=True
        self._terms[term.id] = term

    def extend(self, terms: list[Term]) -> None:
        for t in terms:
            self.register(t)

    def label(self, term_id: str | None) -> str | None:
        if term_id is None:
            return None
        t = self._terms.get(term_id)
        return t.label if t else term_id.replace("_", " ")

    def __contains__(self, term_id: object) -> bool:
        return term_id in self._terms

    def all(self) -> list[Term]:
        return list(self._terms.values())


def _t(group: str, *items: tuple[str, str]) -> list[Term]:
    return [Term(i, label, group) for i, label in items]


PRODUCT_TYPES = [
    *_t("crude & feeds", ("crude_oil", "Crude oil"), ("condensate", "Condensate"), ("refinery_feed", "Refinery feed"),
        ("atmospheric_residue", "Atmospheric residue"), ("vgo", "Vacuum gas oil"),
        ("vacuum_residue", "Vacuum residue"), ("cycle_oil", "Cycle oil (FCC)"), ("slurry_oil", "Slurry / decant oil")),
    *_t("fuels", ("lpg", "LPG"), ("gasoline", "Gasoline"), ("naphtha", "Naphtha"), ("reformate", "Reformate"),
        ("alkylate", "Alkylate"), ("isomerate", "Isomerate"), ("kerosene", "Kerosene"), ("jet_fuel", "Jet fuel"),
        ("diesel", "Diesel"), ("gas_oil", "Gas oil"), ("fuel_oil", "Fuel oil"), ("marine_fuel", "Marine fuel")),
    *_t("heavy products", ("asphalt", "Asphalt / bitumen"), ("petroleum_coke", "Petroleum coke"),
        ("lube_base_oil", "Lubricant base oil"), ("wax", "Wax"), ("sulfur_product", "Sulfur")),
    *_t("gases", ("hydrogen", "Hydrogen"), ("fuel_gas", "Refinery fuel gas"), ("natural_gas", "Natural gas"),
        ("sweet_gas", "Sweet gas"), ("sour_gas", "Sour gas"), ("acid_gas", "Acid gas"), ("flare_gas", "Flare gas"),
        ("offgas", "Off-gas"), ("light_hydrocarbon", "Light hydrocarbon (C1-C4)"),
        ("inert_gas", "Inert / utility gas")),
    *_t("water", ("water", "Water"), ("produced_water", "Produced water"), ("process_water", "Process water"),
        ("sour_water", "Sour water"), ("steam", "Steam / condensate")),
    *_t("chemicals", ("pure_hydrocarbon", "Pure hydrocarbon"), ("aromatics", "Aromatics"), ("olefins", "Olefins"),
        ("paraffins", "Paraffins"), ("naphthenes", "Naphthenes"), ("oxygenate", "Oxygenate"),
        ("alcohol", "Alcohol"), ("solvent", "Solvent"), ("acid", "Acid"), ("amine", "Amine"),
        ("caustic", "Caustic / base"), ("sulfur_compound", "Sulfur compound"),
        ("nitrogen_compound", "Nitrogen compound"), ("petrochemical", "Petrochemical intermediate"),
        ("inorganic", "Inorganic chemical")),
    *_t("materials", ("catalyst", "Catalyst"), ("additive", "Additive"),
        ("pseudo_component", "Pseudo-component"), ("assay_cut", "Assay cut"), ("custom", "User-defined")),
]

REFINERY_SECTIONS = _t(
    "", ("crude_unit", "Crude distillation"), ("vacuum_unit", "Vacuum distillation"), ("desalting", "Desalting"),
    ("fcc", "Fluid catalytic cracking"), ("hydrotreating", "Hydrotreating"), ("hydrocracking", "Hydrocracking"),
    ("reforming", "Catalytic reforming"), ("isomerization", "Isomerisation"), ("alkylation", "Alkylation"),
    ("coking", "Coking"), ("visbreaking", "Visbreaking"), ("gas_plant", "Gas plant / LPG"),
    ("amine_treating", "Amine treating"), ("sulfur_recovery", "Sulfur recovery"),
    ("sour_water", "Sour water stripping"), ("hydrogen_plant", "Hydrogen production"),
    ("fuel_system", "Fuel gas / fuel oil system"), ("flare", "Flare"), ("blending", "Product blending"),
    ("storage", "Storage & terminals"), ("utilities", "Utilities"), ("water_treatment", "Water treatment"),
    ("lubes", "Lube oil plant"), ("asphalt_plant", "Asphalt / bitumen"), ("petrochemicals", "Petrochemicals"),
    ("laboratory", "Laboratory / reference"),
)

FAMILIES = _t(
    "", ("n_paraffin", "n-Paraffin"), ("isoparaffin", "Isoparaffin"), ("olefin", "Olefin"), ("diolefin", "Diolefin"),
    ("naphthene", "Naphthene"), ("aromatic", "Aromatic"), ("polyaromatic", "Polyaromatic"),
    ("oxygenate", "Oxygenate"), ("alcohol", "Alcohol"), ("ether", "Ether"), ("ketone", "Ketone"),
    ("glycol", "Glycol"), ("amine", "Amine"), ("acid", "Acid"), ("base", "Base"),
    ("sulfur_compound", "Sulfur compound"), ("nitrogen_compound", "Nitrogen compound"),
    ("inorganic_gas", "Inorganic gas"), ("inorganic", "Inorganic"), ("element", "Element"),
)


def default_vocabularies() -> dict[str, Vocabulary]:
    out = {name: Vocabulary(name) for name in ("product_types", "refinery_sections", "families")}
    out["product_types"].extend(PRODUCT_TYPES)
    out["refinery_sections"].extend(REFINERY_SECTIONS)
    out["families"].extend(FAMILIES)
    return out
