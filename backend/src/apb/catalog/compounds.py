"""Pure-compound catalog entries built from the ``chemicals`` and ``thermo`` libraries.

``chemicals`` gives identifiers for ~76 000 compounds and evaluated constant data (critical constants, phase
change temperatures, flash/autoignition/flammability data from IEC 60079-20-1 and NFPA 497, refractive
indices, formation enthalpies). ``thermo`` evaluates temperature-dependent properties (densities,
viscosities, vapour pressures, surface tension, thermal conductivity, heat capacity, enthalpy of
vaporisation) with a ranked list of methods for each compound.

Rules that keep the numbers honest
----------------------------------
* Constant data are taken ONLY from data sources, in an explicit order of preference. Estimation methods
  (Joback, Wilson-Jasperson, Suzuki/Crowl-Louvar flammability limits, ...) are never used for constants:
  they produced, for example, a negative lower flammability limit for sulfuric acid.
* Temperature-dependent values are evaluated only inside the chosen method's validity range. A method
  that is a fit to evaluated data (DIPPR/Perry, VDI PPDS, reference-EOS fits, ...) gives quality
  ``reference``; a predictive method (Rackett, Letsou-Stiel, ...) gives ``correlated`` with a wider
  uncertainty. The method name is recorded in every value's source.
* Curated overrides (``overrides``) replace database values where the database is known to be wrong
  (e.g. one source lists sulfur melting at 13 °C) and state their own reference.
* The phase at 15 °C / 1 atm is derived from data melting and boiling points; condensable gases (C3/C4)
  can also be built as *liquefied* entries (saturated liquid at 15 °C), which is how LPG is handled.

Uncertainties are engineering-judgement defaults per data class (labelled as such); users should replace
them where a source states its own uncertainty.
"""

from __future__ import annotations

import bisect
import logging
import math
import re
import threading
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

from apb.catalog.entry import CatalogEntry
from apb.core.errors import InsufficientDataError, Issue, NotFoundError, ValidationError, info, warning
from apb.core.provenance import Confidence, DataQuality, Source
from apb.models.material import Material, MaterialCategory, Phase, StreamRole, make_value
from apb.properties.registry import PropertyRegistry

log = logging.getLogger("apb.catalog.compounds")

T15, T25, T40, T100, T378 = 288.15, 298.15, 313.15, 373.15, 310.9278  # 37.8 °C = 100 °F
P_ATM = 101325.0
M_AIR = 28.9647

# Preferred data sources (first available wins). Anything not listed (estimation methods) is ignored.
_CONST_PREFERENCE: dict[str, tuple[str, ...]] = {
    "Tb": ("HEOS", "CRC_ORG", "CRC_INORG", "WEBBOOK", "COMMON_CHEMISTRY", "YAWS", "WIKIDATA", "PSRK"),
    "Tm": ("CRC_ORG", "CRC_INORG", "WEBBOOK", "COMMON_CHEMISTRY", "OPEN_NTBKM", "WIKIDATA"),
    "Tc": ("HEOS", "IUPAC", "MATTHEWS", "CRC", "WEBBOOK", "PSRK", "PD", "PINAMARTINES", "YAWS"),
    "Pc": ("HEOS", "IUPAC", "MATTHEWS", "CRC", "WEBBOOK", "PSRK", "PD", "PINAMARTINES", "YAWS"),
    "omega": ("HEOS", "PSRK", "PD", "YAWS"),
    "T_flash": ("IEC 60079-20-1 (2010)", "NFPA 497 (2008)", "Serat DIPPR (2017)", "WIKIDATA"),
    "T_autoignition": ("IEC 60079-20-1 (2010)", "NFPA 497 (2008)", "WIKIDATA"),
    "LFL": ("IEC 60079-20-1 (2010)", "NFPA 497 (2008)", "WIKIDATA"),
    "UFL": ("IEC 60079-20-1 (2010)", "NFPA 497 (2008)", "WIKIDATA"),
    "RI": ("CRC", "WIKIDATA"),
    "Hfl": ("ATCT_L", "CRC", "WEBBOOK"),
    "Hfg": ("ATCT_G", "TRC", "CRC", "WEBBOOK", "YAWS", "JANAF"),
    "Hfs": ("ATCT_S", "CRC", "WEBBOOK"),
}

# thermo methods that PREDICT rather than fit compound-specific data.
_PREDICTIVE = {
    "BHIRUD_NORMAL", "CAMPBELL_THODOS", "HTCOSTALD", "HTCOSTALDFIT", "MMSNM0", "MMSNM0FIT", "RACKETT",
    "RACKETTFIT", "TOWNSEND_HALES", "YAMADA_GUNN", "COSTALD", "EOS", "JOBACK", "LETSOU_STIEL",
    "PRZEDZIECKI_SRIDHAR", "GHARAGHEIZI", "LUCAS_GAS", "STIEL_THODOS", "YOON_THODOS", "AMBROSE_WALTON",
    "BOILING_CRITICAL", "EDALAT", "LEE_KESLER_PSAT", "SANJARI", "Aleem", "BROCK_BIRD", "MIQUEU", "PITZER_SIGMA",
    "SASTRI_RAO", "ZUO_STENBY", "BAHADORI_L", "GHARAGHEIZI_L", "LAKSHMI_PRASAD", "NICOLA", "NICOLA_ORIGINAL",
    "SATO_RIEDEL", "SHEFFY_JOHNSON", "DIPPR_9G", "BAHADORI_G", "CHUNG", "DIPPR_9B", "ELI_HANLEY", "EUCKEN",
    "EUCKEN_MOD", "GHARAGHEIZI_G", "DADGOSTAR_SHAW", "ROWLINSON_BONDI", "ROWLINSON_POLING", "LASTOVKA_SHAW",
    "LASTOVKA_S", "GOODMAN", "ALIBAKHSHI", "CHEN", "CLAPEYRON", "LIU", "MORGAN_KOBAYASHI", "PITZER", "RIEDEL",
    "SIVARAMAN_MAGEE_KOBAYASHI", "VELASCO", "VETERE",
}

# (reference-quality relative std, predictive relative std) per temperature-dependent property
_T_UNC = {"density": (0.005, 0.03), "kinematic_viscosity": (0.03, 0.25), "dynamic_viscosity": (0.03, 0.25),
          "true_vapor_pressure": (0.02, 0.10), "surface_tension": (0.03, 0.10), "thermal_conductivity": (0.05, 0.15),
          "heat_capacity": (0.02, 0.10), "latent_heat": (0.02, 0.05)}

_NON_COMBUSTIBLE = {"CO2", "N2", "H2O", "He", "Ar", "O2", "Ne", "Kr", "Xe"}
_HYDROCARBON_FAMILIES = {"n_paraffin", "isoparaffin", "olefin", "diolefin", "naphthene", "aromatic", "polyaromatic"}
_OXYGENATE_FAMILIES = {"oxygenate", "alcohol", "ether"}
_UNC_BASIS = "engineering-judgement default for this data class"

_lock = threading.Lock()


def available() -> bool:
    try:
        import chemicals  # noqa: F401
        import thermo  # noqa: F401
    except ImportError:  # pragma: no cover - both are runtime dependencies
        return False
    return True


def library_versions() -> dict[str, str]:
    import chemicals
    import thermo
    return {"chemicals": chemicals.__version__, "thermo": thermo.__version__}


# ------------------------------------------------------------------------------------------ search
_CAS_QUERY = re.compile(r"^\d{2,7}-\d{2}-\d$")


@dataclass(frozen=True)
class CompoundHit:
    cas: str
    name: str
    formula: str
    mw: float
    smiles: str | None
    synonyms: tuple[str, ...]
    match: str  # what matched: cas | formula | name | synonym

    def to_dict(self) -> dict[str, Any]:
        return {"cas": self.cas, "name": self.name, "formula": self.formula, "mw": self.mw, "smiles": self.smiles,
                "synonyms": list(self.synonyms), "match": self.match}


class _NameIndex:
    """Sorted index of every name and synonym in the chemicals database (built once, ~4 s)."""

    def __init__(self) -> None:
        from chemicals import identifiers as idf
        db = idf.pubchem_db
        db.finish_loading()
        self.db = db
        self.names = sorted(db.name_index)
        self.primary = [(md.common_name or "").lower() for md in db.CAS_index.values()]
        self.primary_md = list(db.CAS_index.values())


_index: _NameIndex | None = None


def _get_index() -> _NameIndex:
    global _index
    with _lock:
        if _index is None:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                _index = _NameIndex()
    return _index


def _cas_str(cas: Any) -> str:
    s = str(cas)
    return s if "-" in s else f"{s[:-3]}-{s[-3:-1]}-{s[-1]}"


def _hit(md: Any, match: str) -> CompoundHit:
    name = md.common_name or md.iupac_name or _cas_str(md.CAS)
    syn = tuple(s for s in (md.synonyms or [])[:8] if s != name)
    return CompoundHit(_cas_str(md.CAS), name, md.formula, round(float(md.MW), 4), md.smiles, syn, match)


def search(query: str, limit: int = 25) -> list[CompoundHit]:
    """Search the compound database by CAS number, formula, name or synonym (prefix, then substring)."""
    q = query.strip().lower()
    if len(q) < 2:
        return []
    idx = _get_index()
    hits: dict[str, CompoundHit] = {}

    def add(md: Any, how: str) -> None:
        if not hasattr(md, "CAS"):  # the chemicals lookups return None or False when nothing matches
            return
        h = _hit(md, how)
        hits.setdefault(h.cas, h)

    if _CAS_QUERY.match(q):
        add(idx.db.search_CAS(q), "cas")
    add(idx.db.search_formula(query.strip()), "formula")
    add(idx.db.name_index.get(q), "name")
    i = bisect.bisect_left(idx.names, q)
    while i < len(idx.names) and idx.names[i].startswith(q) and len(hits) < limit:
        add(idx.db.name_index[idx.names[i]], "synonym")
        i += 1
    if len(hits) < limit and len(q) >= 3:
        for name, md in zip(idx.primary, idx.primary_md, strict=True):
            if q in name:
                add(md, "name")
                if len(hits) >= limit:
                    break
    return list(hits.values())[:limit]


def resolve(identifier: str) -> Any:
    """Exact lookup by CAS, name, synonym, formula, SMILES or InChI -> chemicals metadata."""
    from chemicals.identifiers import search_chemical
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            md = search_chemical(identifier.strip())
        except Exception as exc:  # chemicals raises ValueError for unknown identifiers
            raise NotFoundError(f"compound '{identifier}' not found in the chemicals database",
                                code="COMPOUND.UNKNOWN") from exc
    return md


# ------------------------------------------------------------------------------------------ classification
def classify(atoms: dict[str, float], smiles: str | None) -> str | None:
    """Chemical family from composition and SMILES - only where unambiguous, otherwise None.

    Kekulé aromatic SMILES ("C1=CC=CC=C1") cannot be told apart from olefins without a ring-perception
    library, so unsaturated compounds written that way are left unclassified rather than guessed.
    """
    elems = set(atoms)
    if not smiles:
        return None
    if elems <= {"C", "H"} and "C" in elems:
        if "c" in smiles:
            return "aromatic"
        if "=" in smiles or "#" in smiles:
            return None
        if any(ch.isdigit() for ch in smiles):
            return "naphthene"
        return "isoparaffin" if "(" in smiles else "n_paraffin"
    if elems <= {"C", "H", "O"} and "C" in elems:
        return "oxygenate"
    if "S" in elems and "C" in elems:
        return "sulfur_compound"
    if "N" in elems and "C" in elems:
        return "nitrogen_compound"
    if "C" not in elems:
        return "inorganic"
    return None


# ------------------------------------------------------------------------------------------ building
def _first_data(methods_fn: Callable[..., list[str]], getter: Callable[..., Any], cas: str, key: str,
                **kw: Any) -> tuple[Any, str] | None:
    try:
        methods = methods_fn(cas, **kw) if not kw else methods_fn(CASRN=cas, **kw)
    except Exception:
        return None
    for pref in _CONST_PREFERENCE[key]:
        if pref in methods:
            try:
                v = getter(cas, method=pref) if not kw else getter(CASRN=cas, method=pref, **kw)
            except Exception:
                continue
            if v is not None:
                return v, pref
    return None


def _tvalue(obj: Any, t: float, *, allow_predictive: bool = True) -> tuple[float, str, bool] | None:
    """Value of a thermo T-dependent property at t: (value, method, predictive) within validity limits."""
    try:
        methods = list(obj.valid_methods(t))
    except Exception:
        return None
    ordered = [m for m in methods if m not in _PREDICTIVE]
    if allow_predictive:
        ordered += [m for m in methods if m in _PREDICTIVE]
    for m in ordered:
        try:
            v = obj.calculate(t, m)
        except Exception:
            continue
        if v is not None and math.isfinite(v) and v > 0:
            return float(v), m, m in _PREDICTIVE
    return None


@dataclass
class _Builder:
    registry: PropertyRegistry
    material: Material
    versions: dict[str, str]
    issues: list[Issue]
    # Predictive corresponding-states/group methods were developed for (mostly non-polar) hydrocarbons; for
    # polar and inorganic compounds they can be wrong by an order of magnitude (e.g. sulfuric acid viscosity),
    # so those compounds get data-fitted values only and otherwise the property stays missing.
    allow_predictive: bool = False

    def add(self, pid: str, value: float, unit: str, *, quality: DataQuality, std: float | None = None,
            std_rel: float | None = None, temperature: float | None = None, reference: str, method: str,
            confidence: Confidence | None = None, detail: str | None = None, replace_existing: bool = False) -> None:
        unc = std if std is not None else (abs(value) * std_rel if std_rel is not None else None)
        src = Source("database", reference=reference, method=method, detail=detail)
        try:
            pv, iss = make_value(self.registry, pid, value, unit, quality=quality, confidence=confidence,
                                 uncertainty=unc, temperature=temperature, source=src, method=method)
        except (ValidationError, NotFoundError) as exc:
            self.issues.append(warning("COMPOUND.VALUE_REJECTED",
                                       f"{self.material.name}: {pid} = {value:g} {unit} from {method} rejected "
                                       f"({exc})", property=pid))
            return
        if pv.uncertainty is not None:
            pv = replace(pv, uncertainty=replace(pv.uncertainty, basis=_UNC_BASIS))
        if pid in _SINGLE_VALUED or replace_existing:
            keep = [v for v in self.material.properties.all(pv.property_id)
                    if pid not in _SINGLE_VALUED and not v.conditions.matches(pv.conditions)]
            self.material.properties.remove(pv.property_id)
            for v in keep:
                self.material.properties.add(v)
        self.material.properties.add(pv)
        # typical ranges in the property catalogue describe petroleum streams, not pure compounds
        self.issues.extend(i for i in iss if i.severity.rank >= 1 and i.code != "PROPERTY.ATYPICAL")

    def tdep(self, pid: str, obj: Any, t: float, convert_fn: Callable[[float], float], unit: str,
             label: str) -> float | None:
        r = _tvalue(obj, t, allow_predictive=self.allow_predictive)
        if r is None:
            return None
        raw, method, predictive = r
        value = convert_fn(raw)
        ref_rel, pred_rel = _T_UNC[pid]
        q = DataQuality.CORRELATED if predictive else DataQuality.REFERENCE
        self.add(pid, value, unit, quality=q, std_rel=pred_rel if predictive else ref_rel, temperature=t,
                 reference=f"thermo {self.versions['thermo']}: {label}, method {method}", method=method,
                 confidence=Confidence.LOW if predictive else Confidence.HIGH,
                 detail="predictive method (no compound-specific data)" if predictive else "fit to evaluated data")
        return value


_SINGLE_VALUED = {"molecular_weight", "normal_boiling_point", "melting_point", "critical_temperature",
                  "critical_pressure", "acentric_factor", "flash_point", "autoignition_temperature",
                  "lower_flammability_limit", "upper_flammability_limit", "refractive_index", "hhv", "lhv"}


def build_entry(identifier: str, registry: PropertyRegistry, *, entry_id: str | None = None,
                name: str | None = None, family: str | None = None, product_type: str | None = None,
                refinery_sections: Iterable[str] = (), tags: Iterable[str] = (), liquefied: bool = False,
                overrides: list[dict[str, Any]] | None = None, exclude: Iterable[str] = (),
                phase: str | None = None, synonyms: Iterable[str] = (), description: str = "",
                origin: str = "compound_db", notes: str = "", ron_mon: tuple[float, float] | None = None,
                cetane: float | None = None) -> CatalogEntry:
    """Catalog entry for one pure compound, identified by CAS number, name, formula or SMILES."""
    if not available():  # pragma: no cover
        raise InsufficientDataError("compound database unavailable: install 'chemicals' and 'thermo'",
                                    code="COMPOUND.UNAVAILABLE")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _build(identifier, registry, entry_id, name, family, product_type, tuple(refinery_sections),
                      tuple(tags), liquefied, overrides or [], set(exclude), phase, tuple(synonyms), description,
                      origin, notes, ron_mon, cetane)


def _build(identifier: str, registry: PropertyRegistry, entry_id: str | None, name: str | None,
           family: str | None, product_type: str | None, sections: tuple[str, ...], tags: tuple[str, ...],
           liquefied: bool, overrides: list[dict[str, Any]], exclude: set[str], phase_override: str | None,
           extra_synonyms: tuple[str, ...], description: str, origin: str, notes: str,
           ron_mon: tuple[float, float] | None, cetane: float | None) -> CatalogEntry:
    from chemicals import acentric, critical, phase_change, reaction, refractivity, safety
    from chemicals.combustion import combustion_data
    from chemicals.elements import mass_fractions, simple_formula_parser
    from thermo import Chemical

    md = resolve(identifier)
    cas = _cas_str(md.CAS)
    versions = library_versions()
    ref_chem = f"chemicals {versions['chemicals']}"
    atoms = simple_formula_parser(md.formula)
    mw = float(md.MW)
    common = md.common_name or md.iupac_name or cas
    display = name or (common[:1].upper() + common[1:])
    issues: list[Issue] = []

    def const(key: str, fn_methods: Callable[..., list[str]], fn: Callable[..., Any],
              **kw: Any) -> tuple[Any, str] | None:
        return _first_data(fn_methods, fn, cas, key, **kw)

    tb = const("Tb", phase_change.Tb_methods, phase_change.Tb)
    tm = const("Tm", phase_change.Tm_methods, phase_change.Tm)
    for ov in overrides:  # curated overrides of phase-change data decide the phase too
        if ov["property"] == "melting_point":
            tm = (_to_k(ov), "override")
        if ov["property"] == "normal_boiling_point":
            tb = (_to_k(ov), "override")
    tc = const("Tc", critical.Tc_methods, critical.Tc)

    # ---- phase at 15 °C / 1 atm
    if phase_override:
        phase = Phase(phase_override)
    elif tm is not None and tm[0] > T15:
        phase = Phase.SOLID
    elif tb is not None and tb[0] < T15:
        phase = Phase.GAS
    elif tb is not None or tm is not None:
        phase = Phase.LIQUID
    else:
        phase = Phase.UNKNOWN
    if liquefied:
        if phase != Phase.GAS or tc is None or tc[0] <= T15:
            raise ValidationError(f"{display}: a liquefied entry needs a gas at 15 °C with Tc > 15 °C")
        phase = Phase.LIQUID
    fam = family or classify(atoms, md.smiles)
    ptype = product_type or _default_product_type(fam, atoms)
    mid = entry_id or (f"cas-{cas}" + ("-liq" if liquefied else ""))
    desc = description or (f"Pure compound {common} ({md.formula}, CAS {cas})"
                           + ("; saturated liquid at 15 °C (liquefied under its vapour pressure)" if liquefied else ""))
    m = Material(mid, display + (" (liquefied)" if liquefied and not name else ""), MaterialCategory.PURE_COMPONENT,
                 phase, stream_role=StreamRole.UNSPECIFIED, description=desc[:4000],
                 tags=tuple(dict.fromkeys((*tags, "pure compound"))))
    b = _Builder(registry, m, versions, issues, allow_predictive=set(atoms) <= {"C", "H"})
    ref = DataQuality.REFERENCE

    # ---- exact from formula
    b.add("molecular_weight", mw, "g/mol", quality=DataQuality.CALCULATED, std=0.0,
          reference=f"{ref_chem}: IUPAC atomic weights", method="formula")
    fr = mass_fractions(atoms)
    for el, pid in (("C", "carbon"), ("H", "hydrogen"), ("N", "nitrogen"), ("O", "oxygen"), ("S", "sulfur")):
        # exact for every compound, including 0 wt% for absent elements (so mixtures blend completely)
        b.add(pid, 100.0 * fr.get(el, 0.0), "wt%", quality=DataQuality.CALCULATED, std=0.0,
              reference=f"{ref_chem}: formula {md.formula}", method="formula")

    # ---- constants (data sources only)
    if tb is not None:
        b.add("normal_boiling_point", tb[0], "K", quality=ref, std=0.5, reference=f"{ref_chem}: Tb, {tb[1]}",
              method=tb[1])
    if tm is not None:
        b.add("melting_point", tm[0], "K", quality=ref, std=0.5, reference=f"{ref_chem}: Tm, {tm[1]}",
              method=tm[1])
    if tc is not None:
        b.add("critical_temperature", tc[0], "K", quality=ref, std_rel=0.005, reference=f"{ref_chem}: Tc, {tc[1]}",
              method=tc[1])
    pc = const("Pc", critical.Pc_methods, critical.Pc)
    if pc is not None:
        b.add("critical_pressure", pc[0] / 1000.0, "kPa", quality=ref, std_rel=0.01,
              reference=f"{ref_chem}: Pc, {pc[1]}", method=pc[1])
    om = const("omega", acentric.omega_methods, acentric.omega)
    if om is not None:
        b.add("acentric_factor", om[0], "-", quality=ref, std=0.01, reference=f"{ref_chem}: omega, {om[1]}",
              method=om[1])
    fl = const("T_flash", safety.T_flash_methods, safety.T_flash)
    if fl is not None:
        b.add("flash_point", fl[0], "K", quality=ref, std=3.0, reference=f"{ref_chem}: flash point, {fl[1]}",
              method=fl[1])
    ai = const("T_autoignition", safety.T_autoignition_methods, safety.T_autoignition)
    if ai is not None:
        b.add("autoignition_temperature", ai[0], "K", quality=ref, std=10.0,
              reference=f"{ref_chem}: autoignition, {ai[1]}", method=ai[1])
    for key, pid in (("LFL", "lower_flammability_limit"), ("UFL", "upper_flammability_limit")):
        getter = safety.LFL if key == "LFL" else safety.UFL
        methods_fn = safety.LFL_methods if key == "LFL" else safety.UFL_methods
        r = _first_data(methods_fn, getter, cas, key, Hc=None, atoms=atoms)
        if r is not None and 0 < r[0] < 1:
            b.add(pid, 100.0 * r[0], "vol%", quality=ref, std_rel=0.05, reference=f"{ref_chem}: {key}, {r[1]}",
                  method=r[1])
    ri = const("RI", refractivity.RI_methods, refractivity.RI)
    if ri is not None and ri[0] and ri[0][0]:
        n, t_ri = ri[0]
        if t_ri is None or abs(t_ri - 293.15) <= 5.0:
            b.add("refractive_index", n, "-", quality=ref, std=0.0005, reference=f"{ref_chem}: nD, {ri[1]}",
                  method=ri[1])

    # ---- heating values from formation enthalpy (phase at 25 °C)
    _heating_values(b, md.formula, atoms, mw, cas, phase, reaction, combustion_data, ref_chem)

    # ---- temperature-dependent properties (thermo)
    try:
        chem = Chemical(cas, T=T25, P=P_ATM)
    except Exception as exc:  # pragma: no cover - chemicals knows the CAS but thermo could not build it
        chem = None
        issues.append(info("COMPOUND.NO_THERMO", f"{display}: temperature-dependent data unavailable ({exc})"))
    if chem is not None:
        _thermo_props(b, chem, mw, phase, liquefied, tm, tb, tc)

    # ---- classification-derived composition properties
    _family_props(b, fam, atoms, cas, phase, ref_chem)
    if ron_mon is not None:
        for pid, v in zip(("ron", "mon"), ron_mon, strict=True):
            b.add(pid, v, "-", quality=ref, std=0.0, reference="definition of the octane scale (ASTM D2699/D2700)",
                  method="primary reference fuel")
    if cetane is not None:
        b.add("cetane_number", cetane, "-", quality=ref, std=0.0,
              reference="definition of the cetane scale (ASTM D613)", method="primary reference fuel")

    # ---- curated overrides and exclusions
    for ov in overrides:
        b.add(ov["property"], float(ov["value"]), ov.get("unit") or registry.get(ov["property"]).canonical_unit,
              quality=DataQuality(ov.get("quality", "reference")), std=ov.get("uncertainty"),
              temperature=None if ov.get("temperature") is None else _t_k(ov), reference=ov["reference"],
              method=ov.get("method") or "curated", confidence=None, detail="curated override of database value",
              replace_existing=True)
    for pid in exclude:
        m.properties.remove(pid)

    syns = tuple(dict.fromkeys(s for s in (*extra_synonyms, *(md.synonyms or [])[:12]) if s and s != display))
    entry = CatalogEntry(m, origin, ptype, fam, sections, cas, md.formula, syns, False, notes,
                         (f"{ref_chem}; thermo {versions['thermo']} (Caleb Bell et al.)",), "", 1, issues)
    return entry


def _to_k(ov: dict[str, Any]) -> float:
    from apb.core.units import convert
    return convert(float(ov["value"]), ov.get("unit") or "K", "K")


def _t_k(ov: dict[str, Any]) -> float:
    from apb.core.units import convert
    return convert(float(ov["temperature"]), ov.get("temperature_unit", "degC"), "K")


def _default_product_type(fam: str | None, atoms: dict[str, float]) -> str:
    if fam in _HYDROCARBON_FAMILIES:
        return {"aromatic": "aromatics", "polyaromatic": "aromatics", "olefin": "olefins", "diolefin": "olefins",
                "naphthene": "naphthenes"}.get(fam, "paraffins")
    if fam in _OXYGENATE_FAMILIES:
        return "oxygenate"
    if fam in ("sulfur_compound", "nitrogen_compound", "amine", "acid", "inorganic"):
        return fam
    return "inorganic" if "C" not in atoms else "pure_hydrocarbon" if set(atoms) <= {"C", "H"} else "petrochemical"


def _heating_values(b: _Builder, formula: str, atoms: dict[str, float], mw: float, cas: str, phase: Phase,
                    reaction: Any, combustion_data: Any, ref_chem: str) -> None:
    if formula in _NON_COMBUSTIBLE:
        for pid in ("hhv", "lhv"):
            b.add(pid, 0.0, "MJ/kg", quality=DataQuality.REFERENCE, std=0.0, reference="non-combustible species",
                  method="definition")
        return
    key = {Phase.SOLID: "Hfs", Phase.GAS: "Hfg"}.get(phase, "Hfl")
    fns = {"Hfs": (reaction.Hfs_methods, reaction.Hfs), "Hfl": (reaction.Hfl_methods, reaction.Hfl),
           "Hfg": (reaction.Hfg_methods, reaction.Hfg)}[key]
    hf = _first_data(fns[0], fns[1], cas, key)
    if hf is None:
        return
    try:
        cd = combustion_data(formula, Hf=hf[0])
    except Exception:
        return
    if cd.HHV is None or cd.HHV >= 0:
        return
    hhv = -cd.HHV / mw / 1000.0
    n_h2o = cd.stoichiometry.get("H2O", 0.0)
    lhv = hhv - n_h2o * 44.004 / mw  # ΔHvap(H2O, 25 °C) = 44.004 kJ/mol
    phase_word = {"Hfs": "solid", "Hfl": "liquid", "Hfg": "gas"}[key]
    note = f"from ΔHf°({phase_word}) = {hf[0] / 1000:.2f} kJ/mol ({hf[1]}); products CO2, H2O, SO2, N2"
    b.add("hhv", hhv, "MJ/kg", quality=DataQuality.CALCULATED, std_rel=0.005, reference=f"{ref_chem}: {note}",
          method="combustion stoichiometry")
    b.add("lhv", lhv, "MJ/kg", quality=DataQuality.CALCULATED, std_rel=0.005, reference=f"{ref_chem}: {note}",
          method="combustion stoichiometry; ΔHvap(H2O, 25 °C) = 44.004 kJ/mol")


def _thermo_props(b: _Builder, chem: Any, mw: float, phase: Phase, liquefied: bool,
                  tm: tuple[float, str] | None, tb: tuple[float, str] | None, tc: tuple[float, str] | None) -> None:
    tm_k = tm[0] if tm else 0.0
    tb_k = tb[0] if tb else math.inf
    tc_k = tc[0] if tc else math.inf

    def rho_l(t: float) -> float | None:
        r = _tvalue(chem.VolumeLiquid, t, allow_predictive=b.allow_predictive)
        return None if r is None else mw / 1000.0 / r[0]

    def liquid_at(t: float) -> bool:  # liquid at 1 atm, or saturated liquid for liquefied gases
        return tm_k < t < (tc_k if liquefied else tb_k)

    # density at 15 °C
    if phase == Phase.LIQUID:
        b.tdep("density", chem.VolumeLiquid, T15, lambda v: mw / 1000.0 / v, "kg/m3",
               "saturated-liquid density" if liquefied else "liquid density")
    elif phase == Phase.GAS:
        try:
            from thermo import Chemical
            g = Chemical(chem.CAS, T=T15, P=P_ATM)
            rho_g = float(g.rhog)
            if math.isfinite(rho_g) and rho_g > 0:
                b.add("density", rho_g, "kg/m3", quality=DataQuality.CALCULATED, std_rel=0.005, temperature=T15,
                      reference=f"thermo {b.versions['thermo']}: gas density at 15 °C, 101.325 kPa",
                      method="thermo Chemical.rhog (virial)")
        except Exception:  # pragma: no cover
            pass
        b.add("gas_relative_density", mw / M_AIR, "-", quality=DataQuality.CALCULATED, std=0.0,
              reference="ideal-gas relative density M/M_air (M_air = 28.9647 g/mol, ISO 6976)", method="ideal gas")
    # kinematic viscosity (liquids) at 40 and 100 °C
    for t in (T40, T100):
        if liquid_at(t):
            mu = _tvalue(chem.ViscosityLiquid, t, allow_predictive=b.allow_predictive)
            rho = rho_l(t)
            if mu is not None and rho:
                raw, method, predictive = mu
                ref_rel, pred_rel = _T_UNC["kinematic_viscosity"]
                b.add("kinematic_viscosity", raw / rho * 1e6, "mm2/s",
                      quality=DataQuality.CORRELATED if predictive else DataQuality.REFERENCE,
                      std_rel=pred_rel if predictive else ref_rel, temperature=t,
                      reference=f"thermo {b.versions['thermo']}: liquid viscosity ({method}) / liquid density",
                      method=method, confidence=Confidence.LOW if predictive else Confidence.HIGH)
    if phase == Phase.GAS and not liquefied:
        b.tdep("dynamic_viscosity", chem.ViscosityGas, T25, lambda v: v * 1000.0, "mPa*s", "gas viscosity")
    # vapour pressure at 37.8 °C (below Tc)
    if tc_k > T378 and (phase == Phase.LIQUID or liquefied) and tm_k < T378:
        b.tdep("true_vapor_pressure", chem.VaporPressure, T378, lambda v: v / 1000.0, "kPa", "vapour pressure")
    # properties at 25 °C in the phase present at 25 °C
    at25_liquid = liquid_at(T25)
    at25_gas = (not liquefied) and tb_k < T25
    if at25_liquid:
        b.tdep("surface_tension", chem.SurfaceTension, T25, lambda v: v * 1000.0, "mN/m", "surface tension")
        b.tdep("thermal_conductivity", chem.ThermalConductivityLiquid, T25, lambda v: v, "W/(m*K)",
               "liquid thermal conductivity")
        b.tdep("heat_capacity", chem.HeatCapacityLiquid, T25, lambda v: v / mw, "kJ/(kg*K)", "liquid heat capacity")
    elif at25_gas:
        b.tdep("thermal_conductivity", chem.ThermalConductivityGas, T25, lambda v: v, "W/(m*K)",
               "gas thermal conductivity")
        b.tdep("heat_capacity", chem.HeatCapacityGas, T25, lambda v: v / mw, "kJ/(kg*K)", "ideal-gas heat capacity")
    # latent heat at the normal boiling point
    if tb is not None and tb_k < tc_k:
        b.tdep("latent_heat", chem.EnthalpyVaporization, tb_k, lambda v: v / mw, "kJ/kg",
               "enthalpy of vaporisation at Tb")


def _family_props(b: _Builder, fam: str | None, atoms: dict[str, float], cas: str, phase: Phase,
                  ref_chem: str) -> None:
    """Group-type composition of a pure compound follows from its structure (0 or 100 %)."""
    def put(pid: str, v: float, unit: str = "wt%") -> None:
        b.add(pid, v, unit, quality=DataQuality.CALCULATED, std=0.0,
              reference=f"structure classification ({fam})", method="classification")

    if fam in _HYDROCARBON_FAMILIES:
        para = fam in ("n_paraffin", "isoparaffin")
        put("paraffins", 100.0 if para else 0.0)
        put("n_paraffins", 100.0 if fam == "n_paraffin" else 0.0)
        put("isoparaffins", 100.0 if fam == "isoparaffin" else 0.0)
        put("olefins", 100.0 if fam in ("olefin", "diolefin") else 0.0)
        put("diolefins", 100.0 if fam == "diolefin" else 0.0)
        put("naphthenes", 100.0 if fam == "naphthene" else 0.0)
        put("aromatics", 100.0 if fam in ("aromatic", "polyaromatic") else 0.0)
        put("polyaromatics", 100.0 if fam == "polyaromatic" else 0.0)
        put("benzene", 100.0 if cas == "71-43-2" else 0.0)
        put("oxygenates", 0.0)
    elif fam in _OXYGENATE_FAMILIES:
        for pid in ("paraffins", "olefins", "naphthenes", "aromatics", "benzene"):
            put(pid, 0.0)
        put("oxygenates", 100.0)
    if phase == Phase.GAS:
        b.add("h2s_content", 100.0 if cas == "7783-06-4" else 0.0, "mol%", quality=DataQuality.CALCULATED, std=0.0,
              reference=f"{ref_chem}: identity", method="identity")
