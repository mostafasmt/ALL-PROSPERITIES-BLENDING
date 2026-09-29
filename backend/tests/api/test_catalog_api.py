"""Material catalog HTTP API: search/filter, custom materials, blending catalog entries, preflight, import with
provenance, export, compounds, pseudo-components, project exchange and database migrations."""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from apb.io.tables import to_xlsx
from apb_server import migrate
from apb_server.main import create_app
from apb_server.settings import Settings

API = "/api/v1"
BLEND_IDS = ["kerosene_generic", "asphalt_50_70", "diesel_en590", "lpg_commercial", "hydrogen"]


@pytest.fixture(scope="module")
def client():
    app = create_app(Settings(database_url="sqlite://", log_json=False, log_level="WARNING", max_upload_mb=1.0))
    with TestClient(app) as c:
        yield c


def search(client, **params) -> dict:
    r = client.get(f"{API}/catalog/materials", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def custom(eid: str = "my_custom", **extra) -> dict:
    return {"id": eid, "name": "My custom stream", "category": "refinery_stream", "phase": "liquid",
            "product_type": "gas_oil",
            "properties": [{"property": "density", "value": 870, "unit": "kg/m3", "temperature": 15},
                           {"property": "sulfur", "value": 0.9, "unit": "wt%", "quality": "measured",
                            "confidence": "high", "uncertainty": 0.02,
                            "source": {"kind": "lab", "reference": "LIMS 99"}}], **extra}


# ------------------------------------------------------------------------------------------ search
def test_search_filters_facets_and_sorting(client) -> None:
    everything = search(client, limit=500)
    assert everything["total"] >= 190
    assert {"category", "phase", "product_type", "family", "origin"} <= set(everything["facets"])
    for q, expected in (("kerosene", "kerosene_generic"), ("bitumen", "asphalt_50_70"), ("7783-06-4", "hydrogen_sulfide"),
                        ("C7H8", "toluene"), ("jet a-1", "jet_a1_generic"), ("hydrogen", "hydrogen")):
        res = search(client, q=q)
        assert expected in [i["id"] for i in res["items"]], q
    assert search(client, q="hydrogen")["items"][0]["id"] == "hydrogen"  # exact name ranks first
    gases = search(client, phase="gas", limit=500)
    assert gases["total"] > 20 and all(i["phase"] == "gas" for i in gases["items"])
    # facet counts ignore their own filter so other values stay selectable
    assert {f["value"] for f in gases["facets"]["phase"]} >= {"gas", "liquid"}
    multi = search(client, category=["catalyst", "additive"], limit=500)
    assert {i["category"] for i in multi["items"]} == {"catalyst", "additive"}
    by_section = search(client, section="amine_treating", limit=500)
    assert "mdea" in [i["id"] for i in by_section["items"]]
    by_score = search(client, sort="-completeness", limit=5)["items"]
    assert by_score[0]["completeness"]["score"] >= by_score[-1]["completeness"]["score"]
    page2 = search(client, limit=10, offset=10)
    assert page2["offset"] == 10 and len(page2["items"]) == 10


def test_property_range_filter_converts_units_and_rejects_wrong_ones(client) -> None:
    wt = search(client, prop="sulfur", prop_min=1, prop_max=6, prop_unit="wt%", limit=500)
    ppm = search(client, prop="sulfur", prop_min=10000, prop_max=60000, prop_unit="mg/kg", limit=500)
    assert wt["total"] > 5 and {i["id"] for i in wt["items"]} == {i["id"] for i in ppm["items"]}
    assert "fuel_oil_hsfo" in {i["id"] for i in wt["items"]}
    light = search(client, prop="density", prop_max=0.6, prop_unit="g/cm3", limit=500)
    assert "propane_liq" in {i["id"] for i in light["items"]}
    bad = client.get(f"{API}/catalog/materials", params={"prop": "density", "prop_min": 1, "prop_unit": "degC"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "UNIT.MISMATCH"
    assert search(client, has_property="penetration", limit=500)["total"] >= 2


def test_taxonomy_packs_and_meta(client) -> None:
    tax = client.get(f"{API}/catalog/taxonomy").json()
    assert "catalyst" in tax["categories"] and len(tax["product_types"]) > 40 and len(tax["refinery_sections"]) > 20
    assert {p["id"] for p in tax["profiles"]} >= {"diesel", "kerosene", "gas", "pure_liquid"}
    packs = client.get(f"{API}/catalog/packs").json()
    assert packs["counts_by_origin"]["builtin"] >= 170 and packs["compound_database"]
    assert client.get(f"{API}/meta").json()["catalog_materials"] >= 190


# ------------------------------------------------------------------------------------------ custom materials
def test_custom_material_lifecycle(client) -> None:
    r = client.post(f"{API}/catalog/materials", json={"id": "bare_min", "name": "Only the basics",
                                                       "category": "mixture", "phase": "liquid"})
    assert r.status_code == 201, r.text  # unknown properties may be left out entirely
    assert r.json()["completeness"]["ready"] is False and r.json()["origin"] == "user"
    r = client.post(f"{API}/catalog/materials", json=custom())
    assert r.status_code == 201
    d = r.json()
    s = next(p for p in d["data"]["properties"] if p["property"] == "sulfur")
    assert s["quality"] == "measured" and s["source"]["reference"] == "LIMS 99" and s["confidence"] == "high"
    assert set(d["completeness"]["missing_required"]) >= {"kinematic_viscosity", "flash_point"}
    dup = client.post(f"{API}/catalog/materials", json=custom())
    assert dup.status_code == 422 and dup.json()["error"]["code"] == "CATALOG.EXISTS"
    upd = client.put(f"{API}/catalog/materials/my_custom",
                     json=custom(properties=[*custom()["properties"],
                                             {"property": "flash_point", "value": 70, "unit": "degC"}]))
    assert upd.status_code == 200 and upd.json()["version"] == 2
    est = client.post(f"{API}/catalog/materials/my_custom/estimate", json={}).json()
    assert {e["property_id"] for e in est["estimates"]} >= {"specific_gravity", "api_gravity"} and est["applied"] == 0
    applied = client.post(f"{API}/catalog/materials/my_custom/estimate", json={"apply": True}).json()
    assert applied["applied"] > 0
    after = client.get(f"{API}/catalog/materials/my_custom").json()
    sg = next(p for p in after["data"]["properties"] if p["property"] == "specific_gravity")
    assert sg["quality"] in ("calculated", "correlated") and sg["source"]["kind"] == "correlation"
    assert next(p for p in after["data"]["properties"] if p["property"] == "density")["value"] == 870  # untouched
    bad_unit = client.post(f"{API}/catalog/materials", json=custom("bad_unit", properties=[
        {"property": "sulfur", "value": 1, "unit": "mm2/s"}]))
    assert bad_unit.status_code == 422 and bad_unit.json()["error"]["code"] == "UNIT.MISMATCH"
    bad_cas = client.post(f"{API}/catalog/materials", json=custom("bad_cas", cas="108-88-4"))
    assert bad_cas.status_code == 422 and bad_cas.json()["error"]["code"] == "CATALOG.BAD_CAS"
    assert client.delete(f"{API}/catalog/materials/bare_min").status_code == 204
    assert client.get(f"{API}/catalog/materials/bare_min").status_code == 404


def test_builtin_entries_are_read_only_but_can_be_duplicated(client) -> None:
    r = client.put(f"{API}/catalog/materials/kerosene_generic", json={**custom(), "id": "kerosene_generic"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "CATALOG.READ_ONLY"
    assert client.delete(f"{API}/catalog/materials/kerosene_generic").json()["error"]["code"] == "CATALOG.READ_ONLY"
    assert client.post(f"{API}/catalog/materials/kerosene_generic/estimate",
                       json={"apply": True}).json()["error"]["code"] == "CATALOG.READ_ONLY"
    d = client.post(f"{API}/catalog/materials/kerosene_generic/duplicate", json={"name": "Kerosene tank 12"})
    assert d.status_code == 201 and not d.json()["read_only"] and d.json()["name"] == "Kerosene tank 12"
    assert d.json()["property_count"] == client.get(f"{API}/catalog/materials/kerosene_generic").json()[
        "property_count"]


def test_mixture_defined_by_any_catalog_entries(client) -> None:
    mix = {"id": "my_fuel_gas", "name": "My fuel gas", "category": "gas", "phase": "gas", "composition_basis": "mole",
           "composition": [{"component": "methane", "amount": 60}, {"component": "hydrogen", "amount": 30},
                           {"component": "ethane", "amount": 10}]}
    r = client.post(f"{API}/catalog/materials", json=mix)
    assert r.status_code == 201, r.text
    props = {p["property"]: p for p in r.json()["data"]["properties"]}
    assert props["molecular_weight"]["canonical_value"] == pytest.approx(0.6 * 16.043 + 0.3 * 2.016 + 0.1 * 30.069,
                                                                         rel=2e-3)
    assert "hhv" in props and props["molecular_weight"]["quality"] in ("calculated", "reference")
    over = client.post(f"{API}/catalog/materials", json={**mix, "id": "over", "composition": [
        {"component": "methane", "amount": 80}, {"component": "hydrogen", "amount": 40}]})
    assert over.status_code == 422 and over.json()["error"]["code"] == "MATERIAL.COMPOSITION_SUM"
    basis = client.post(f"{API}/catalog/materials", json={**mix, "id": "basis", "composition_basis": "barrel"})
    assert basis.status_code == 422


def test_completeness_of_an_unsaved_document(client) -> None:
    rep = client.post(f"{API}/catalog/completeness", json={"material": custom("draft"), "product_type": "diesel"}).json()
    assert rep["profile"]["id"] == "diesel" and not rep["ready"] and "cetane_number" in rep["missing_required"]


# ------------------------------------------------------------------------------------------ blending catalog entries
def components(unit: str = "wt%") -> list[dict]:
    comps = [{"catalog_id": i, "amount": 18.0, "unit": unit} for i in BLEND_IDS]
    return [*comps, {"catalog_id": "my_custom", "amount": 10.0, "unit": unit}]


def test_blend_kerosene_asphalt_diesel_lpg_hydrogen_and_custom(client) -> None:
    client.post(f"{API}/catalog/materials", json=custom())  # no-op if the lifecycle test created it
    r = client.post(f"{API}/calc/blend", json={"recipe": {"id": "any", "name": "any mix", "components": components()}})
    assert r.status_code == 200, r.text
    blend = r.json()["result"]["blend"]
    by = {p["key"]: p for p in blend["properties"]}
    assert by["sulfur"]["status"] == "calculated" and 0.3 < by["sulfur"]["value"] < 2.0
    visc = next(p for k, p in by.items() if k.startswith("kinematic_viscosity"))
    assert visc["status"] == "not_blendable"
    assert any(i["code"] == "BLEND.PHASE_NOT_APPLICABLE" for i in visc["issues"])
    flagged = [p for p in blend["properties"] if "My custom stream" in p["missing_components"]]
    assert flagged, "properties missing for the custom material must name it"
    # the recipe is stored self-contained: the calculation record holds the resolved catalog documents
    rec = client.get(f"{API}/calculations/{r.json()['calculation_id']}").json()
    names = [c["material"]["name"] for c in rec["input"]["recipe"]["components"]]
    assert "Hydrogen" in names and "My custom stream" in names


def test_vol_percent_gas_with_liquids_is_rejected(client) -> None:
    r = client.post(f"{API}/calc/blend", json={"recipe": {"id": "v", "name": "v", "components": components("vol%")}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "BLEND.PHASE_BASIS"
    unknown = client.post(f"{API}/calc/blend", json={"recipe": {"id": "u", "name": "u", "components": [
        {"catalog_id": "no_such_material", "amount": 100, "unit": "wt%"}]}})
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "CATALOG.UNKNOWN"
    both = client.post(f"{API}/calc/blend", json={"recipe": {"id": "b", "name": "b", "components": [
        {"catalog_id": "hydrogen", "material_id": "x", "amount": 100, "unit": "wt%"}]}})
    assert both.status_code == 422


def test_preflight_requires_acknowledgement_and_blocks_invalid_bases(client) -> None:
    pf = client.post(f"{API}/catalog/preflight", json={"components": components()}).json()
    assert pf["ok"] and pf["requires_acknowledgement"]
    codes = {w["code"] for w in pf["warnings"]}
    assert {"PREFLIGHT.INCOMPLETE", "PREFLIGHT.ESTIMATED", "PREFLIGHT.PARTIAL", "BLEND.MIXED_PHASE"} <= codes
    by = {c["material_id"]: c for c in pf["components"]}
    assert by["hydrogen"]["phase"] == "gas" and not by["my_custom"]["ready"]
    cov = {c["property_id"]: c for c in pf["coverage"]}
    assert cov["kinematic_viscosity"]["status"] == "not_applicable" and cov["kinematic_viscosity"]["reason"]
    assert cov["sulfur"]["status"] in ("complete", "partial")
    bad = client.post(f"{API}/catalog/preflight", json={"components": components("vol%")}).json()
    assert not bad["ok"] and bad["errors"][0]["code"] == "BLEND.PHASE_BASIS"
    clean = client.post(f"{API}/catalog/preflight", json={"components": [
        {"catalog_id": "toluene", "amount": 50, "unit": "wt%"}, {"catalog_id": "benzene", "amount": 50, "unit": "wt%"}],
        "properties": ["density", "molecular_weight"]}).json()
    assert clean["ok"] and all(c["status"] == "complete" for c in clean["coverage"])


def test_optimize_and_cuts_accept_catalog_entries(client) -> None:
    opt = client.post(f"{API}/calc/optimize", json={
        "components": [{"catalog_id": "diesel_en590", "cost": 700}, {"catalog_id": "kerosene_generic", "cost": 650},
                       {"catalog_id": "lco_generic", "cost": 500}],
        "constraints": [{"property_id": "density", "min": 820, "max": 845, "unit": "kg/m3", "temperature_c": 15}],
        "basis": "volume"})
    assert opt.status_code == 200, opt.text
    cuts = client.post(f"{API}/calc/distillation/cuts", json={"catalog_id": "sample-light_crude"})
    assert cuts.status_code == 200 and cuts.json()["result"]["cuts"]


# ------------------------------------------------------------------------------------------ import / export
def test_import_preserves_provenance_and_validates_units(client) -> None:
    csv = ("material_id,material_name,category,phase,product_type,synonyms,property,component,value,unit,temperature,"
           "quality,confidence,uncertainty,source\n"
           "imp_naphtha,Imported naphtha,blendstock,liquid,naphtha,LSR;light naphtha,density,,720,kg/m3,15,measured,"
           "high,0.5,Lab report 42\n"
           "imp_naphtha,,,,,,sulfur,,120,mg/kg,,correlated,medium,5,Lab report 42\n"
           "imp_mix,Imported LPG,mixture,liquid,lpg,,,propane_liq,60,wt%,,,,,\n"
           "imp_mix,,,,,,,n_butane_liq,40,wt%,,,,,\n")
    r = client.post(f"{API}/catalog/import", files={"file": ("lims.csv", csv.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    assert set(r.json()["created"]) == {"imp_naphtha", "imp_mix"} and not r.json()["rejected"]
    d = client.get(f"{API}/catalog/materials/imp_naphtha").json()
    assert d["origin"] == "import" and d["product_type"] == "naphtha" and "LSR" in d["synonyms"]
    s = next(p for p in d["data"]["properties"] if p["property"] == "sulfur")
    assert (s["quality"], s["confidence"], s["value"], s["unit"]) == ("correlated", "medium", 120, "mg/kg")
    assert s["uncertainty"] == pytest.approx(5e-4) and s["uncertainty_unit"] == "wt%"  # 5 mg/kg, stored canonically
    assert s["source"] == {"kind": "import", "reference": "Lab report 42", "method": None, "detail": "row 3"}
    mix = client.get(f"{API}/catalog/materials/imp_mix").json()
    assert mix["data"]["composition_basis"] == "mass" and mix["has_composition"]
    assert any(p["property"] == "density" for p in mix["data"]["properties"])  # computed from the composition
    # incompatible units and mixed composition bases are rejected with the reason
    for bad, code in (("material_id,property,value,unit\nb1,density,720,degC\n", "UNIT.MISMATCH"),
                      ("material_id,property,component,value,unit\nb2,,propane,50,wt%\nb2,,n_butane,50,mol%\n",
                       "IMPORT.COMPOSITION_BASIS"),
                      ("material_id,property,component,value,unit\nb3,,propane,50,kg\n", "IMPORT.COMPOSITION_UNIT")):
        rr = client.post(f"{API}/catalog/import", files={"file": ("bad.csv", bad.encode(), "text/csv")})
        assert rr.status_code == 422 and rr.json()["error"]["code"] == code, rr.text
    assert client.get(f"{API}/catalog/materials/b1").status_code == 404


def test_import_xlsx_wide_and_json_pack_and_round_trip_export(client) -> None:
    xlsx = to_xlsx({"materials": (["material_id", "material_name", "category", "density [kg/m3]",
                                   "kinematic_viscosity@40C [mm2/s]", "product_type"],
                                  [{"material_id": "xl_go", "material_name": "XL gas oil", "category": "blendstock",
                                    "density [kg/m3]": 845, "kinematic_viscosity@40C [mm2/s]": 3.1,
                                    "product_type": "gas_oil"}])})
    r = client.post(f"{API}/catalog/import", files={"file": ("wide.xlsx", xlsx, "application/octet-stream")})
    assert r.status_code == 200 and r.json()["created"] == ["xl_go"], r.text
    exported = client.get(f"{API}/catalog/export", params={"format": "json", "ids": "xl_go,imp_naphtha"})
    assert exported.status_code == 200
    pack = exported.json()
    assert {m["id"] for m in pack["materials"]} == {"xl_go", "imp_naphtha"}
    for m in pack["materials"]:
        m["id"] = m["id"] + "_copy"
    r = client.post(f"{API}/catalog/import", files={"file": ("pack.json", json.dumps(pack).encode(), "application/json")})
    assert set(r.json()["created"]) == {"xl_go_copy", "imp_naphtha_copy"}
    copy = client.get(f"{API}/catalog/materials/imp_naphtha_copy").json()
    s = next(p for p in copy["data"]["properties"] if p["property"] == "sulfur")
    assert (s["quality"], s["confidence"], s["source"]["reference"]) == ("correlated", "medium", "Lab report 42")
    # read-only ids cannot be overwritten by an import
    r = client.post(f"{API}/catalog/import", files={"file": ("x.json", json.dumps(
        {"id": "hydrogen", "name": "H2 impostor"}).encode(), "application/json")})
    assert r.json()["rejected"][0]["id"] == "hydrogen"
    csv = client.get(f"{API}/catalog/export", params={"format": "csv", "ids": "imp_naphtha"}).text
    assert "Lab report 42" in csv and "canonical_value" in csv
    xl = client.get(f"{API}/catalog/export", params={"format": "xlsx", "ids": "imp_naphtha"})
    assert xl.content[:2] == b"PK"
    from openpyxl import load_workbook
    assert set(load_workbook(io.BytesIO(xl.content)).sheetnames) == {"properties", "materials"}


# ------------------------------------------------------------------------------------------ compounds, pseudo
def test_compound_database_search_and_add(client) -> None:
    hits = client.get(f"{API}/catalog/compounds/search", params={"q": "1-octanol"}).json()
    assert hits[0]["cas"] == "111-87-5"
    r = client.post(f"{API}/catalog/compounds", json={"identifier": "111-87-5"})
    assert r.status_code == 201 and r.json()["origin"] == "compound_db" and r.json()["cas"] == "111-87-5"
    assert r.json()["property_count"] > 8
    # a compound that is already built in is returned instead of duplicated
    tol = client.post(f"{API}/catalog/compounds", json={"identifier": "toluene"})
    assert tol.json()["id"] == "toluene" and tol.json()["origin"] == "builtin"
    liq = client.post(f"{API}/catalog/compounds", json={"identifier": "74-98-6", "liquefied": True, "id": "propane_sat"})
    assert liq.status_code == 201 and liq.json()["phase"] == "liquid"
    assert client.post(f"{API}/catalog/compounds", json={"identifier": "not-a-chemical-xyz"}).status_code in (404, 422)


def test_pseudo_components_preview_and_save(client) -> None:
    r = client.post(f"{API}/catalog/pseudo-components", json={"catalog_id": "sample-light_crude", "n": 4})
    pcs = r.json()["pseudo_components"]
    assert r.status_code == 200 and len(pcs) == 4 and not r.json()["saved"]
    saved = client.post(f"{API}/catalog/pseudo-components", json={"catalog_id": "sample-light_crude",
                                                                   "cut_points_c": [150, 350], "save": True,
                                                                   "prefix": "lc-pc"}).json()["saved"]
    assert saved == ["lc-pc1", "lc-pc2", "lc-pc3"]
    e = client.get(f"{API}/catalog/materials/lc-pc2").json()
    assert e["origin"] == "assay" and e["category"] == "pseudo_component"
    none = client.post(f"{API}/catalog/pseudo-components", json={"catalog_id": "hydrogen"})
    assert none.status_code == 422 and none.json()["error"]["code"] == "PSEUDO.NO_CURVE"


# ------------------------------------------------------------------------------------------ projects
def test_copy_catalog_entries_into_a_project_and_publish_back(client) -> None:
    p = client.post(f"{API}/projects", json={"name": "catalog project"}).json()["id"]
    r = client.post(f"{API}/projects/{p}/materials/from-catalog", json={"catalog_ids": BLEND_IDS})
    assert r.status_code == 201 and r.json()["added"] == BLEND_IDS
    m = client.get(f"{API}/projects/{p}/materials/hydrogen").json()
    assert "catalog:hydrogen" in m["data"]["tags"]
    again = client.post(f"{API}/projects/{p}/materials/from-catalog", json={"catalog_ids": ["hydrogen"]})
    assert again.status_code == 422 and again.json()["error"]["code"] == "MATERIAL.EXISTS"
    rep = client.post(f"{API}/projects/{p}/materials/from-catalog", json={"catalog_ids": ["hydrogen"], "replace": True})
    assert rep.json()["updated"] == ["hydrogen"]
    assert client.get(f"{API}/projects/{p}/materials/hydrogen").json()["version"] == 2
    # blend project materials and catalog entries together
    bl = client.post(f"{API}/calc/blend", json={"project_id": p, "recipe": {"id": "x", "name": "x", "components": [
        {"material_id": "kerosene_generic", "amount": 60, "unit": "wt%"},
        {"catalog_id": "jet_a1_generic", "amount": 40, "unit": "wt%"}]}})
    assert bl.status_code == 200
    client.post(f"{API}/projects/{p}/materials", json={"id": "tank_7", "name": "Tank 7 slops", "category": "blend",
                                                       "phase": "liquid", "properties": [
                                                           {"property": "density", "value": 880, "unit": "kg/m3",
                                                            "temperature": 15}]})
    pub = client.post(f"{API}/projects/{p}/materials/tank_7/publish", json={"catalog_id": "site_tank_7_slops"})
    assert pub.status_code == 201 and pub.json()["origin"] == "user"
    assert search(client, q="Tank 7")["items"][0]["id"] == "site_tank_7_slops"


# ------------------------------------------------------------------------------------------ migrations
def test_migrations_create_catalog_tables_and_upgrade_legacy_databases(tmp_path) -> None:
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    assert migrate.upgrade(fresh) == migrate.head_revision()
    tables = set(inspect(fresh).get_table_names())
    assert {"projects", "materials", "catalog_materials", "catalog_property_index", "alembic_version"} <= tables
    # a database created before migrations existed (baseline tables only) is stamped, then upgraded
    legacy = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    from apb_server.db import Base
    Base.metadata.create_all(legacy, tables=[t for n, t in Base.metadata.tables.items()
                                             if not n.startswith("catalog")])
    assert "catalog_materials" not in inspect(legacy).get_table_names()
    migrate.upgrade(legacy)
    assert "catalog_materials" in inspect(legacy).get_table_names()
    assert migrate.upgrade(legacy) == migrate.head_revision()  # idempotent


def test_shipped_catalog_examples(client) -> None:
    from pathlib import Path

    from apb.plugins import build_environment
    ex = Path(__file__).resolve().parents[3] / "examples"
    r = client.post(f"{API}/catalog/import", files={"file": ("catalog_import.csv",
                                                            (ex / "catalog_import.csv").read_bytes(), "text/csv")})
    assert r.status_code == 200 and set(r.json()["created"]) == {"kero_t12", "site_fuel_gas"}, r.text
    kero = client.get(f"{API}/catalog/materials/kero_t12").json()
    assert kero["completeness"]["missing_required"] == ["distillation"] and "DPK" in kero["synonyms"]
    assert set(kero["sections"]) == {"storage", "blending"}
    gas = client.get(f"{API}/catalog/materials/site_fuel_gas").json()
    props = {p["property"]: p for p in gas["data"]["properties"]}
    assert props["molecular_weight"]["canonical_value"] == pytest.approx(
        0.55 * 16.043 + 0.25 * 2.016 + 0.12 * 30.069 + 0.06 * 44.097 + 0.02 * 34.081, rel=2e-3)
    assert gas["completeness"]["ready"]
    env = build_environment(env={"APB_CATALOG_PATH": str(ex / "catalog_packs")}, load_plugins=False)
    crude = env.catalog.get("example_crude_x")
    assert crude.origin == "plugin" and crude.material.properties.best("sulfur").source.kind == "lab"
    assert not [i for i in env.catalog.issues if i.severity.rank >= 1]
