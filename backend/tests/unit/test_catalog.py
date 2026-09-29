"""Material catalog engine: built-in content, provenance, free selection and blending of any materials,
unit/basis validation, completeness, estimation, pseudo-components, compounds and plugin extensibility."""

from __future__ import annotations

import json
import textwrap

import pytest

from apb.blending.engine import BlendComponent, BlendOptions, BlendRecipe
from apb.catalog import compounds as compound_db
from apb.catalog.completeness import completeness
from apb.catalog.entry import CatalogEntry, valid_cas
from apb.catalog.pseudo import pseudo_components
from apb.core.errors import APBError, ValidationError
from apb.core.provenance import Confidence, DataQuality
from apb.correlations.registry import apply_estimates, estimate_missing
from apb.io.serialization import material_from_dict
from apb.models.material import Material, MaterialCategory, Phase, make_value
from apb.plugins import Environment, build_environment

# One or more entries for every material class the application must offer out of the box.
REQUIRED = {
    "crude oils": ["crude_light_sweet", "crude_medium_sour", "crude_heavy_sour", "crude_extra_heavy",
                   "condensate_generic"],
    "kerosene / jet": ["kerosene_generic", "jet_a1_generic"],
    "gasoline / naphtha": ["gasoline_en228", "naphtha_light", "naphtha_heavy", "reformate_generic",
                           "alkylate_generic", "isomerate_generic", "fcc_gasoline_generic"],
    "diesel / gas oil": ["diesel_en590", "gas_oil_straight_run", "lco_generic"],
    "fuel oil": ["fuel_oil_vlsfo", "fuel_oil_hsfo"],
    "heavy streams": ["vgo_generic", "atmospheric_residue_generic", "vacuum_residue_generic", "slurry_oil_generic"],
    "asphalt / coke": ["asphalt_50_70", "asphalt_160_220", "petcoke_green", "petcoke_calcined"],
    "LPG and light ends": ["lpg_commercial", "propane", "propane_liq", "n_butane", "isobutane", "propylene",
                           "butylenes_mixed", "butene_1"],
    "gases": ["hydrogen", "sour_gas_generic", "sweet_gas_generic", "flare_gas_generic", "refinery_fuel_gas",
              "natural_gas_sweet", "h2_rich_offgas", "acid_gas_generic", "hydrogen_sulfide", "methane", "nitrogen"],
    "sulfur": ["sulfur"],
    "waters": ["water", "produced_water", "process_water", "sour_water", "boiler_feed_water"],
    "alcohols / oxygenates": ["methanol", "ethanol", "mtbe", "etbe"],
    "BTX / aromatics": ["benzene", "toluene", "p_xylene", "o_xylene", "m_xylene", "xylenes_mixed", "naphthalene"],
    "paraffins / naphthenes / olefins": ["n_heptane", "isooctane", "cyclohexane", "methylcyclohexane", "ethylene",
                                         "hexene_1"],
    "lubes and waxes": ["base_oil_group_i_sn150", "base_oil_pao4", "paraffin_wax", "microcrystalline_wax"],
    "solvents": ["white_spirit", "sulfolane", "nmp", "furfural"],
    "acids / bases": ["sulfuric_acid_98", "hydrogen_fluoride", "caustic_50"],
    "amines": ["mdea", "mdea_50", "mea", "dea"],
    "catalysts": ["cat_como_hds", "cat_nimo_ht", "cat_fcc_ecat", "cat_reforming_ptre", "cat_claus_alumina"],
    "additives": ["add_pour_point_depressant", "add_corrosion_inhibitor", "ehn", "bht"],
    "petrochemical intermediates": ["styrene", "cumene", "butadiene_13"],
    "samples": ["sample-light_crude", "sample-kerosene"],
}


@pytest.fixture(scope="module")
def env() -> Environment:
    return build_environment(env={}, load_plugins=False)


def entry(env: Environment, eid: str) -> CatalogEntry:
    return env.catalog.get(eid)


# ------------------------------------------------------------------------------------------ content
def test_catalog_covers_every_material_class(env: Environment) -> None:
    assert len(env.catalog) >= 190
    missing = {cls: [i for i in ids if i not in {e.id for e in env.catalog}] for cls, ids in REQUIRED.items()}
    assert not {k: v for k, v in missing.items() if v}
    assert not [i for i in env.catalog.issues if i.severity.rank >= 1]
    categories = {e.material.category for e in env.catalog}
    assert {MaterialCategory.CRUDE_OIL, MaterialCategory.PRODUCT, MaterialCategory.PURE_COMPONENT, MaterialCategory.GAS,
            MaterialCategory.CATALYST, MaterialCategory.ADDITIVE, MaterialCategory.WATER} <= categories


def test_every_builtin_value_has_provenance(env: Environment) -> None:
    for e in env.catalog:
        for pv in e.material.properties:
            assert pv.source.kind and pv.quality in DataQuality, (e.id, pv.property_id)
        if e.template and e.origin == "builtin":
            # templates never claim to be better than typical values
            for pv in e.material.properties:
                assert pv.quality in (DataQuality.ESTIMATED, DataQuality.CALCULATED, DataQuality.CORRELATED,
                                      DataQuality.REFERENCE, DataQuality.ASSUMED), (e.id, pv.property_id)
                if pv.quality == DataQuality.ESTIMATED:
                    assert pv.confidence in (Confidence.LOW, Confidence.UNRELIABLE), (e.id, pv.property_id)
                    assert pv.uncertainty is not None and pv.uncertainty.std is not None, (e.id, pv.property_id)


def test_compound_values_are_reference_data_with_sources(env: Environment) -> None:
    tol = entry(env, "toluene").material
    mw = tol.properties.best("molecular_weight")
    assert mw.value == pytest.approx(92.138, abs=0.01) and mw.quality in (DataQuality.REFERENCE, DataQuality.CALCULATED)
    tb = tol.properties.best("normal_boiling_point")
    assert tb.value == pytest.approx(383.75, abs=0.5) and tb.source.reference
    s = entry(env, "sulfur").material.properties.best("melting_point")
    assert s.value == pytest.approx(388.36, abs=1.0)  # CRC value preferred over a non-physical database entry
    assert entry(env, "toluene").cas == "108-88-3" and valid_cas("108-88-3") and not valid_cas("108-88-4")


def test_mixture_templates_are_computed_from_their_composition(env: Environment) -> None:
    lpg = entry(env, "lpg_commercial").material
    assert lpg.composition and lpg.phase == Phase.LIQUID
    rho = lpg.properties.best("density", 288.15)
    assert 500 < rho.value < 580 and rho.quality in (DataQuality.CALCULATED, DataQuality.ESTIMATED)
    rfg = entry(env, "refinery_fuel_gas").material
    assert rfg.phase == Phase.GAS and rfg.properties.best("wobbe_index") is not None


def test_templates_get_typical_mw_and_heating_value_by_correlation(env: Environment) -> None:
    jet = entry(env, "jet_a1_generic").material
    mw = jet.properties.best("molecular_weight")
    assert 140 < mw.value < 185 and mw.quality == DataQuality.ESTIMATED and mw.confidence == Confidence.LOW
    assert "estimated from the template" in (mw.source.detail or "")
    for eid in ("asphalt_50_70", "diesel_en590", "kerosene_generic", "fuel_oil_hsfo", "crude_heavy_sour"):
        m = entry(env, eid).material
        assert m.properties.has("molecular_weight") and m.properties.has("hhv"), eid


# ------------------------------------------------------------------------------------------ free selection + blend
def custom_material(env: Environment) -> Material:
    m, issues = material_from_dict({
        "id": "my_custom", "name": "My custom stream", "category": "refinery_stream", "phase": "liquid",
        "properties": [{"property": "density", "value": 870, "unit": "kg/m3", "temperature": 15},
                       {"property": "sulfur", "value": 0.9, "unit": "wt%", "quality": "measured",
                        "source": {"kind": "lab", "reference": "LIMS 99"}}]}, env.properties)
    assert not issues
    return m


def test_blend_any_mix_of_catalog_materials_on_mass_basis(env: Environment) -> None:
    ids = ["kerosene_generic", "asphalt_50_70", "diesel_en590", "lpg_commercial", "hydrogen"]
    comps = [BlendComponent(entry(env, i).material, 18.0, "wt%") for i in ids]
    comps.append(BlendComponent(custom_material(env), 10.0, "wt%"))
    res = env.engine.blend(BlendRecipe("b", "any mix", comps), BlendOptions(uncertainty="linear"))
    by = {p.key: p for p in res.properties}
    sulfur = by["sulfur"]
    assert sulfur.value is not None and sulfur.status == "calculated"
    # hydrogen contributes no sulfur; the custom stream brings its measured 0.9 wt%
    assert 0.3 < sulfur.value < 2.0
    # phase-specific properties are not applicable to a gas + liquid blend (reported, not invented)
    visc = next(p for k, p in by.items() if k.startswith("kinematic_viscosity"))
    assert visc.status == "not_blendable" and any(i.code == "BLEND.PHASE_NOT_APPLICABLE" for i in visc.issues)
    # properties the custom stream lacks are flagged with the component named
    hhv = by["hhv"]
    assert hhv.status in ("range", "missing") and "My custom stream" in hhv.missing_components
    assert any(i.code == "BLEND.MIXED_PHASE" for i in res.fractions.issues)


def test_vol_percent_with_gas_and_liquid_is_rejected(env: Environment) -> None:
    comps = [BlendComponent(entry(env, "kerosene_generic").material, 90.0, "vol%"),
             BlendComponent(entry(env, "hydrogen").material, 10.0, "vol%")]
    with pytest.raises(ValidationError) as exc:
        env.engine.blend(BlendRecipe("b", "bad", comps))
    assert exc.value.code == "BLEND.PHASE_BASIS"


def test_mixed_fraction_bases_are_rejected(env: Environment) -> None:
    comps = [BlendComponent(entry(env, "kerosene_generic").material, 50.0, "vol%"),
             BlendComponent(entry(env, "diesel_en590").material, 50.0, "wt%")]
    with pytest.raises(ValidationError) as exc:
        env.engine.blend(BlendRecipe("b", "bad", comps))
    assert exc.value.code == "BLEND.MIXED_BASES"


@pytest.mark.parametrize(("pid", "unit"), [("density", "degC"), ("sulfur", "mm2/s"), ("flash_point", "kg/m3"),
                                           ("kinematic_viscosity", "wt%")])
def test_incompatible_units_are_rejected(env: Environment, pid: str, unit: str) -> None:
    with pytest.raises(APBError) as exc:
        make_value(env.properties, pid, 1.0, unit)
    assert exc.value.code == "UNIT.MISMATCH"


def test_composition_basis_and_sum_are_validated(env: Environment) -> None:
    base = {"id": "m", "name": "m", "composition": [{"component": "propane", "amount": 60},
                                                    {"component": "n_butane", "amount": 40}]}
    m, _ = material_from_dict({**base, "composition_basis": "mass"}, env.properties)
    assert m.composition == {"propane": 60.0, "n_butane": 40.0}
    with pytest.raises(ValidationError):
        material_from_dict({**base, "composition_basis": "barrels"}, env.properties)
    with pytest.raises(ValidationError) as exc:
        material_from_dict({**base, "composition_basis": "mole", "composition": [
            {"component": "propane", "amount": 70}, {"component": "n_butane", "amount": 40}]}, env.properties)
    assert exc.value.code == "MATERIAL.COMPOSITION_SUM"


# ------------------------------------------------------------------------------------------ completeness, estimates
def test_completeness_flags_missing_required_properties(env: Environment) -> None:
    m = custom_material(env)
    rep = completeness(m, env.profiles, product_type="diesel")
    assert rep["profile"]["id"] == "diesel" and not rep["ready"]
    assert {"kinematic_viscosity", "flash_point", "cetane_number", "distillation"} <= set(rep["missing_required"])
    kero = entry(env, "kerosene_generic")
    rep = completeness(kero.material, env.profiles, product_type=kero.product_type)
    assert rep["ready"] and "density" in rep["estimated_required"]  # typical values: usable, but flagged
    statuses = {r["status"] for r in rep["rows"]}
    assert statuses <= {"known", "correlated", "estimated", "unreliable", "missing"}


def test_estimates_fill_gaps_without_overwriting_data(env: Environment) -> None:
    m, _ = material_from_dict({
        "id": "go", "name": "gas oil", "category": "blendstock", "phase": "liquid",
        "properties": [{"property": "density", "value": 850, "unit": "kg/m3", "temperature": 15},
                       {"property": "molecular_weight", "value": 240, "unit": "g/mol"}],
        "distillation": [{"type": "D86", "basis": "volume", "unit": "degC",
                          "points": [[10, 220], [50, 290], [90, 350]]}]}, env.properties)
    ests = estimate_missing(m, env.correlations)
    ids = {e.property_id for e in ests}
    assert {"specific_gravity", "api_gravity", "watson_k", "critical_temperature", "cetane_index"} <= ids
    assert "molecular_weight" not in ids  # measured value kept
    added = apply_estimates(m, ests)
    assert added > 5 and m.properties.best("molecular_weight").value == 240
    ci = m.properties.best("cetane_index")
    assert ci.quality in (DataQuality.CORRELATED, DataQuality.CALCULATED) and ci.source.reference


# ------------------------------------------------------------------------------------------ pseudo-components
def test_pseudo_components_from_an_assay(env: Environment) -> None:
    crude = entry(env, "sample-light_crude").material
    pcs = pseudo_components(crude, env.properties, env.engine, n=6)
    assert 5 <= len(pcs) <= 6
    tb = [p.material.properties.best("normal_boiling_point").value for p in pcs]
    assert tb == sorted(tb)
    assert sum(p.material.metadata["yield_vol"] for p in pcs) == pytest.approx(100.0, abs=0.5)
    for p in pcs:
        assert p.material.category == MaterialCategory.PSEUDO_COMPONENT and p.origin == "assay"
        for pid in ("specific_gravity", "molecular_weight", "critical_temperature", "acentric_factor"):
            pv = p.material.properties.best(pid)
            # correlated from the assay; never better than the assay data it comes from
            assert pv is not None and pv.quality in (DataQuality.CORRELATED, DataQuality.ESTIMATED), pid
    with pytest.raises(ValidationError):
        pseudo_components(entry(env, "hydrogen").material, env.properties, env.engine)


# ------------------------------------------------------------------------------------------ compound database
def test_any_compound_can_be_added_from_the_compound_database(env: Environment) -> None:
    hits = compound_db.search("1-octanol")
    assert hits and hits[0].cas == "111-87-5"
    assert compound_db.search("108-88-3")[0].name.lower() == "toluene"
    e = compound_db.build_entry("111-87-5", env.properties)
    m = e.material
    assert e.origin == "compound_db" and e.cas == "111-87-5" and e.formula == "C8H18O"
    assert m.properties.best("molecular_weight").value == pytest.approx(130.23, abs=0.05)
    assert m.properties.best("normal_boiling_point").value == pytest.approx(468.3, abs=3)
    for pv in m.properties:
        assert pv.source.reference or pv.source.method, pv.property_id


# ------------------------------------------------------------------------------------------ extensibility
PLUGIN = textwrap.dedent('''
    from apb.catalog.completeness import Profile
    from apb.catalog.taxonomy import Term
    from apb.core.provenance import Confidence, DataQuality
    from apb.correlations.registry import Estimate, Estimator
    from apb.properties.registry import PropertyDefinition, PropertyGroup

    def _bio(ctx):
        if ctx.has("bio_content") or ctx.value("oxygen") is None:
            return []
        return [Estimate("bio_content", ctx.value("oxygen") * 2.5, "wt%", "bio_from_oxygen", "2.5 x O", "plugin test",
                         DataQuality.CORRELATED, Confidence.LOW, 5.0, ())]

    def register(api):
        api.add_property(PropertyDefinition("bio_content", "Bio-based carbon", PropertyGroup.PHYSICAL, "composition",
                                            "wt%", "linear_mass", hard_min=0.0, hard_max=100.0))
        api.add_term("product_types", Term("bio_naphtha", "Bio-naphtha", "renewables", "HVO naphtha"))
        api.add_profile(Profile("bio_naphtha", "Bio-naphtha", ("density", "bio_content")), ("bio_naphtha",))
        api.add_estimator(Estimator("bio_from_oxygen", "Bio content from oxygen", ("bio_content",), ("oxygen",),
                                    _bio, "plugin test"))
        api.add_material({"id": "plugin_bio_naphtha", "name": "Bio-naphtha (plugin)", "category": "blendstock",
                          "phase": "liquid", "product_type": "bio_naphtha",
                          "properties": [{"property": "density", "value": 700, "unit": "kg/m3", "temperature": 15,
                                          "quality": "reference"},
                                         {"property": "bio_content", "value": 100, "unit": "wt%"}]})
''')


def test_plugins_and_catalog_packs_extend_everything_without_core_changes(tmp_path, monkeypatch) -> None:
    (tmp_path / "apb_test_plugin.py").write_text(PLUGIN, encoding="utf-8")
    (tmp_path / "apb_broken_plugin.py").write_text("def register(api):\n    raise RuntimeError('boom')\n",
                                                   encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    packs = tmp_path / "packs"
    packs.mkdir()
    (packs / "site.json").write_text(json.dumps({
        "pack": {"id": "site_pack", "name": "Site data"},
        "defaults": {"quality": "measured", "confidence": "high", "source": {"kind": "lab", "reference": "site LIMS"}},
        "materials": [{"id": "site_crude_x", "name": "Crude X (site)", "category": "crude_oil", "phase": "liquid",
                       "product_type": "crude_oil", "cas": None,
                       "properties": [{"property": "api_gravity", "value": 33.1, "unit": "-"},
                                      {"property": "sulfur", "value": 1.9, "unit": "wt%"}]},
                      {"id": "bad_entry", "name": "bad", "properties": [{"property": "density", "value": 1,
                                                                          "unit": "degC"}]}]}), encoding="utf-8")
    env = build_environment(env={"APB_PLUGINS": "apb_test_plugin, apb_broken_plugin",
                                 "APB_CATALOG_PATH": str(packs)})
    loaded = {p["name"]: p for p in env.plugins}
    assert loaded["apb_test_plugin"]["loaded"] and loaded["apb_test_plugin"]["added"]["materials"] == 1
    assert not loaded["apb_broken_plugin"]["loaded"]
    assert any(i.code == "PLUGIN.FAILED" for i in env.plugin_issues)
    # plugin property, vocabulary, profile, estimator and material are all live
    assert "bio_content" in env.properties and "bio_naphtha" in env.catalog.vocabularies["product_types"]
    bio = env.catalog.get("plugin_bio_naphtha")
    assert bio.origin == "plugin"
    assert completeness(bio.material, env.profiles, product_type="bio_naphtha")["ready"]
    m, _ = material_from_dict({"id": "x", "name": "x", "properties": [{"property": "oxygen", "value": 4,
                                                                          "unit": "wt%"}]}, env.properties)
    assert any(e.property_id == "bio_content" and e.value == 10 for e in estimate_missing(m, env.correlations))
    # the plugin property blends with the registered rule
    res = env.engine.blend(BlendRecipe("b", "b", [BlendComponent(bio.material, 50, "wt%"),
                                                   BlendComponent(env.catalog.get("naphtha_light").material, 50,
                                                                  "wt%")]))
    assert next(p for p in res.properties if p.key == "bio_content").status in ("range", "missing")
    # data pack: defaults applied, provenance kept, bad entry rejected with a report (not fatal)
    x = env.catalog.get("site_crude_x")
    s = x.material.properties.best("sulfur")
    assert s.quality == DataQuality.MEASURED and s.source.reference == "site LIMS" and x.pack == "site_pack"
    assert any(i.code == "CATALOG.ENTRY_REJECTED" and "bad_entry" in i.message for i in env.catalog.issues)


# ------------------------------------------------------------------------------------------ in-memory catalog API
def test_in_memory_search_filters(env: Environment) -> None:
    c = env.catalog
    assert c.search("toluene")[0].id == "toluene"
    gases = c.search(phase="gas")
    assert gases and all(e.material.phase == Phase.GAS for e in gases)
    assert all(e.product_type == "kerosene" for e in c.search(product_type="kerosene"))
    assert {e.id for e in c.search(section="amine_treating")} >= {"mdea"}
    heavy = c.search(prop=("sulfur", 3.0, None))  # canonical wt%
    assert heavy and all(any(v.value >= 3.0 for v in e.material.properties.all("sulfur")) for e in heavy)
    assert all(e.material.properties.has("penetration") for e in c.search(has_property="penetration"))
    assert c.search("no such material xyz") == []
    assert c.by_cas("74-98-6").id == "propane"  # the gas, not the liquefied variant
    with pytest.raises(ValidationError) as exc:
        c.add(c.get("toluene"))
    assert exc.value.code == "CATALOG.DUPLICATE"


def test_composition_edge_cases_are_reported(env: Environment) -> None:
    from apb.catalog.registry import Catalog
    cat = Catalog(env.properties, env.engine)
    cat.add(env.catalog.get("propane"))
    cat.add(env.catalog.get("n_butane"))

    def mix(eid: str, comp: list[dict]) -> CatalogEntry:
        e = CatalogEntry.from_dict({"id": eid, "name": eid, "phase": "gas", "composition_basis": "mole",
                                    "composition": comp}, env.properties, origin="user")
        cat.add(e)
        return e

    unknown = mix("u", [{"component": "propane", "amount": 50}, {"component": "unobtainium", "amount": 50}])
    assert cat.compute_from_composition(unknown)[0].code == "CATALOG.COMPONENT_UNKNOWN"
    partial = mix("p", [{"component": "propane", "amount": 40}, {"component": "n_butane", "amount": 40}])
    codes = [i.code for i in cat.compute_from_composition(partial)]
    assert "CATALOG.COMPOSITION_NORMALISED" in codes and "CATALOG.COMPOSITION_RESOLVED" in codes
    mw = partial.material.properties.best("molecular_weight").value
    assert mw == pytest.approx((44.097 + 58.123) / 2, rel=1e-3)
    # mixtures of mixtures resolve in dependency order; cycles are reported
    outer = mix("outer", [{"component": "p", "amount": 50}, {"component": "propane", "amount": 50}])
    a = mix("a", [{"component": "b", "amount": 100}])
    b = mix("b", [{"component": "a", "amount": 100}])
    cat.resolve_compositions([outer, a, b])
    assert outer.material.properties.has("molecular_weight")
    assert any(i.code == "CATALOG.COMPOSITION_CYCLE" for i in a.issues)
