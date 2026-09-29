"""HTTP API tests (FastAPI TestClient, in-memory SQLite)."""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient

from apb.io.tables import to_xlsx
from apb_server.main import create_app
from apb_server.settings import Settings

API = "/api/v1"


@pytest.fixture
def client():
    app = create_app(Settings(database_url="sqlite://", log_json=False, log_level="WARNING", max_upload_mb=1.0))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def pid(client) -> str:
    return client.get(f"{API}/projects").json()[0]["id"]


# ------------------------------------------------------------------------------ reference data
def test_reference_endpoints(client) -> None:
    assert client.get(f"{API}/health").json()["status"] == "ok"
    meta = client.get(f"{API}/meta").json()
    assert meta["properties"] > 100 and meta["components"] > 50
    props = client.get(f"{API}/properties").json()
    assert any(p["id"] == "flash_point" and p["safety_critical"] for p in props)
    units = client.get(f"{API}/units").json()
    degf = next(u for u in units["temperature"]["units"] if u["unit"] == "degF")
    assert 212 * degf["factor"] + degf["offset"] == pytest.approx(373.15)
    assert client.post(f"{API}/units/convert", json={"value": 1, "from_unit": "bbl", "to_unit": "L"}).json()[
        "value"] == pytest.approx(158.987294928)
    assert client.post(f"{API}/units/convert", json={"value": 2, "from_unit": "degC", "to_unit": "degF",
                                                     "difference": True}).json()["value"] == pytest.approx(3.6)
    bad = client.post(f"{API}/units/convert", json={"value": 1, "from_unit": "wt%", "to_unit": "vol%"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "UNIT.MISMATCH"
    assert any(r["id"] == "refutas" for r in client.get(f"{API}/rules").json())
    assert any(s["id"] == "en590_diesel" for s in client.get(f"{API}/specs").json())
    comps = client.get(f"{API}/components").json()
    assert any(c["id"] == "CH4" for c in comps)
    assert client.get(f"{API}/components/methane").json()["sources"]["tc"]
    assert client.get(f"{API}/components/unobtainium").status_code == 404
    assert len(client.get(f"{API}/reactions/library").json()) > 20
    assert "full_range" in client.get(f"{API}/cut-presets").json()
    assert "disclaimer" in client.get(f"{API}/samples").json()


def test_security_headers_and_request_id(client) -> None:
    r = client.get(f"{API}/health", headers={"X-Request-ID": "abc"})
    assert r.headers["X-Request-ID"] == "abc"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_request_too_large(client, pid) -> None:
    big = b"x" * (2 * 1024 * 1024)
    r = client.post(f"{API}/projects/import", content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


# ------------------------------------------------------------------------------ projects & materials
MAT = {"id": "test_oil", "name": "Test oil", "category": "blendstock",
       "properties": [{"property": "density", "value": 850, "unit": "kg/m3", "temperature": 15},
                      {"property": "sulfur", "value": 0.1, "unit": "wt%"}]}


def test_project_crud_and_audit(client) -> None:
    r = client.post(f"{API}/projects", json={"name": "P1", "description": "d"})
    assert r.status_code == 201
    p = r.json()
    assert client.put(f"{API}/projects/{p['id']}", json={"name": "P2"}).json()["name"] == "P2"
    assert client.get(f"{API}/projects/{p['id']}").json()["material_count"] == 0
    assert client.delete(f"{API}/projects/{p['id']}").status_code == 204
    assert client.get(f"{API}/projects/{p['id']}").status_code == 404
    actions = [e["action"] for e in client.get(f"{API}/audit", params={"project_id": p["id"]}).json()]
    assert {"project.create", "project.update", "project.delete"} <= set(actions)
    assert client.post(f"{API}/projects", json={"name": ""}).status_code == 422


def test_material_versioning(client, pid) -> None:
    r = client.post(f"{API}/projects/{pid}/materials", json=MAT, headers={"X-APB-User": "eng<script>1"})
    assert r.status_code == 201 and r.json()["version"] == 1
    assert client.post(f"{API}/projects/{pid}/materials", json=MAT).json()["error"]["code"] == "MATERIAL.EXISTS"
    upd = {**MAT, "properties": [*MAT["properties"], {"property": "flash_point", "value": 70, "unit": "degC"}]}
    r = client.put(f"{API}/projects/{pid}/materials/test_oil", json=upd, params={"note": "added flash"})
    assert r.json()["version"] == 2
    versions = client.get(f"{API}/projects/{pid}/materials/test_oil/versions").json()
    assert [v["version"] for v in versions] == [1, 2] and versions[1]["note"] == "added flash"
    assert client.put(f"{API}/projects/{pid}/materials/other", json=upd).json()["error"]["code"] == \
        "MATERIAL.ID_MISMATCH"
    bad = {**MAT, "id": "bad", "properties": [{"property": "density", "value": -5, "unit": "kg/m3"}]}
    r = client.post(f"{API}/projects/{pid}/materials", json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PROPERTY.NON_PHYSICAL"
    audit = client.get(f"{API}/audit", params={"project_id": pid}).json()
    assert any(e["actor"] == "engscript1" for e in audit)  # sanitised actor header
    full = client.get(f"{API}/projects/{pid}/materials", params={"full": True}).json()
    assert any(m["key"] == "test_oil" and m["data"] for m in full)
    assert client.delete(f"{API}/projects/{pid}/materials/test_oil").status_code == 204
    assert client.get(f"{API}/projects/{pid}/materials/test_oil").status_code == 404


def test_material_import_csv_xlsx_json(client, pid) -> None:
    csv = b"material_id,material_name,density [kg/m3],sulfur [ppmw]\nimp1,Imported 1,830,9\n"
    r = client.post(f"{API}/projects/{pid}/materials/import", files={"file": ("m.csv", csv, "text/csv")})
    assert r.json()["created"] == 1
    xlsx = to_xlsx({"materials": (["material_id", "density [kg/m3]"], [{"material_id": "imp2", "density [kg/m3]": 800}]),
                    "distillation": (["material_id", "curve_type", "percent", "temperature"],
                                     [{"material_id": "imp2", "curve_type": "D86", "percent": p, "temperature": t}
                                      for p, t in ((0, 150), (50, 200), (100, 250))])})
    r = client.post(f"{API}/projects/{pid}/materials/import", files={"file": ("m.xlsx", xlsx, "application/octet-stream")})
    assert r.json()["created"] == 1
    data = client.get(f"{API}/projects/{pid}/materials/imp2").json()["data"]
    assert data["distillation"][0]["type"] == "D86"
    js = json.dumps({"materials": [{**MAT, "id": "imp3"}]}).encode()
    assert client.post(f"{API}/projects/{pid}/materials/import", files={"file": ("m.json", js)}).json()["created"] == 1
    again = client.post(f"{API}/projects/{pid}/materials/import", files={"file": ("m.csv", csv, "text/csv")}).json()
    assert again["updated"] == 1
    r = client.post(f"{API}/projects/{pid}/materials/import", files={"file": ("m.exe", b"MZ")})
    assert r.json()["error"]["code"] == "IMPORT.FILE_TYPE"
    huge = b"material_id,density [kg/m3]\n" + b"x,800\n" * 250000
    assert client.post(f"{API}/projects/{pid}/materials/import", files={"file": ("h.csv", huge)}).status_code in (413, 422)


def test_scenarios_and_project_exchange(client, pid) -> None:
    sc = client.post(f"{API}/projects/{pid}/scenarios", json={"name": "S", "kind": "blend", "input": {"a": 1}}).json()
    assert client.put(f"{API}/projects/{pid}/scenarios/{sc['id']}",
                      json={"name": "S2", "kind": "blend", "input": {"a": 2}}).json()["name"] == "S2"
    assert client.delete(f"{API}/projects/{pid}/scenarios/{sc['id']}").status_code == 204
    assert client.delete(f"{API}/projects/{pid}/scenarios/{sc['id']}").status_code == 404
    doc = client.get(f"{API}/projects/{pid}/export").json()
    assert doc["format"] == "apb-project" and len(doc["materials"]) == 15
    r = client.post(f"{API}/projects/import", content=json.dumps(doc), headers={"Content-Type": "application/json"})
    assert r.status_code == 201 and r.json()["material_count"] == 15 and r.json()["scenario_count"] == 5
    assert client.post(f"{API}/projects/import", content=b'{"format":"x"}').json()["error"]["code"] == "IMPORT.FORMAT"
    new = client.post(f"{API}/projects", json={"name": "Empty"}).json()
    assert client.post(f"{API}/projects/{new['id']}/load-samples").json() == {"materials": 15, "scenarios": 5}


# ------------------------------------------------------------------------------ calculations
def test_blend_with_spec_save_and_rerun(client, pid) -> None:
    body = {"project_id": pid, "spec_id": "en590_diesel", "save_as_material": True,
            "recipe": {"id": "my_diesel", "name": "My diesel", "components": [
                {"material_id": "ulsd", "amount": 80, "unit": "vol%"},
                {"material_id": "kerosene", "amount": 12, "unit": "vol%"},
                {"material_id": "hdt_lco", "amount": 8, "unit": "vol%"}]},
            "options": {"uncertainty": "monte_carlo", "mc_samples": 500,
                        "measured": [{"property": "flash_point", "value": 60, "unit": "degC"}]}}
    r = client.post(f"{API}/calc/blend", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    res = out["result"]
    assert res["spec_report"]["spec_id"] == "en590_diesel"
    fp = next(p for p in res["blend"]["properties"] if p["property_id"] == "flash_point")
    assert fp["status"] == "measured"
    assert out["saved_material"]["key"] == "my_diesel"
    assert client.get(f"{API}/projects/{pid}/materials/my_diesel").json()["category"] == "blend"
    rerun = client.post(f"{API}/calculations/{out['calculation_id']}/rerun").json()
    assert rerun["reproducible"] and rerun["input_hash_verified"]
    hist = client.get(f"{API}/calculations", params={"project_id": pid, "kind": "blend"}).json()
    assert hist[0]["id"] == out["calculation_id"]
    full = client.get(f"{API}/calculations/{out['calculation_id']}").json()
    assert full["input"]["recipe"]["components"][0]["material"]["id"] == "ulsd"  # self-contained record
    assert client.get(f"{API}/calculations/nope").status_code == 404
    assert client.post(f"{API}/calculations/nope/rerun").status_code == 404


def test_blend_inline_nested_and_custom_spec(client) -> None:
    inner = {"id": "inner", "name": "inner", "components": [{"material": MAT, "amount": 1, "unit": "kg"}]}
    body = {"recipe": {"id": "outer", "name": "outer", "components": [
        {"recipe": inner, "amount": 50, "unit": "kg"},
        {"material": {**MAT, "id": "other", "properties": [{"property": "density", "value": 800, "unit": "kg/m3",
                                                            "temperature": 15},
                                                           {"property": "sulfur", "value": 0.3, "unit": "wt%"}]},
         "amount": 50, "unit": "kg"}]},
            "spec": {"id": "c", "name": "custom", "limits": [{"property_id": "sulfur", "max": 2500, "unit": "ppmw"}]}}
    out = client.post(f"{API}/calc/blend", json=body).json()["result"]
    s = next(p for p in out["blend"]["properties"] if p["property_id"] == "sulfur")
    assert s["value"] == pytest.approx(0.2)
    assert out["spec_report"]["checks"][0]["max"] == pytest.approx(0.25) and out["spec_report"]["status"] == "pass"
    two = client.post(f"{API}/calc/blend", json={"recipe": {"id": "x", "name": "x", "components": [
        {"material_id": "a", "material": MAT, "amount": 1, "unit": "kg"}]}})
    assert two.status_code == 422 and two.json()["error"]["code"] == "REQUEST.INVALID"
    assert client.post(f"{API}/calc/blend", json={**body, "save_as_material": True}).status_code == 422
    assert client.post(f"{API}/calc/blend", json={**body, "spec_id": "nope"}).status_code == 404
    bad = client.post(f"{API}/calc/blend", json={"recipe": {"id": "x", "name": "x", "components": [
        {"material": MAT, "amount": 50, "unit": "vol%"}, {"material": {**MAT, "id": "b"}, "amount": 40,
                                                         "unit": "vol%"}]}})
    assert bad.json()["error"]["code"] == "BLEND.FRACTION_SUM"


def test_optimize_endpoint(client, pid) -> None:
    ids = ["reformate", "fcc_gasoline", "alkylate", "isomerate", "n_butane", "mtbe"]
    body = {"project_id": pid, "components": [{"material_id": i, "cost": 600 + 10 * k, "max_amount": 0.1
                                               if i in ("n_butane", "mtbe") else None} for k, i in enumerate(ids)],
            "constraints": [{"property_id": "ron", "min": 95}, {"property_id": "rvp", "min": 45, "max": 60,
                                                                  "unit": "kPa"},
                            {"property_id": "benzene", "max": 1.0, "unit": "vol%"}]}
    out = client.post(f"{API}/calc/optimize", json=body).json()
    assert out["result"]["status"] == "optimal"
    assert sum(out["result"]["fractions"].values()) == pytest.approx(1.0)
    spec = client.post(f"{API}/calc/optimize", json={**body, "constraints": [], "spec_id": "en228_gasoline"}).json()
    assert spec["result"]["status"] in ("optimal", "infeasible")
    assert client.post(f"{API}/calc/optimize", json={**body, "constraints": []}).json()["error"]["code"] == \
        "OPT.NO_CONSTRAINTS"
    both = {**body, "components": [{"material_id": "reformate", "material": MAT}]}
    assert client.post(f"{API}/calc/optimize", json=both).status_code == 422


def test_distillation_endpoints(client, pid) -> None:
    curve = {"type": "D86", "points": [[0, 165.6], [10, 176.7], [30, 193.3], [50, 206.7], [70, 222.8],
                                       [90, 242.8], [100, 260]]}
    tbp = client.post(f"{API}/calc/distillation/convert", json={"curve": curve}).json()["result"]["curve"]
    assert tbp["curve_type"] == "TBP"
    back = client.post(f"{API}/calc/distillation/convert",
                       json={"curve": {**curve, "type": "TBP", "points": tbp["points"]}, "target": "D86"}).json()
    assert back["result"]["curve"]["points"][3][1] == pytest.approx(206.7, abs=1e-6)
    same = client.post(f"{API}/calc/distillation/convert", json={"curve": curve, "target": "D86"}).json()
    assert same["result"]["curve"]["curve_type"] == "D86"
    sd = {"type": "D2887", "points": [[5, 150], [50, 300], [95, 450]]}
    assert client.post(f"{API}/calc/distillation/convert", json={"curve": sd, "target": "D86"}).json()[
        "result"]["curve"]["curve_type"] == "D86"
    interp = client.post(f"{API}/calc/distillation/interpolate", json={"curve": curve, "percents": [5, 50, 99]})
    rows = interp.json()["result"]["points"]
    assert rows[1]["temperature_c"] == pytest.approx(206.7) and not rows[1]["extrapolated"]
    noisy = {"type": "TBP", "points": [[10, 100], [30, 150], [50, 140], [70, 200], [90, 260]]}
    rec = client.post(f"{API}/calc/distillation/interpolate", json={"curve": noisy, "reconcile": True,
                                                                     "smooth": True}).json()["result"]
    assert rec["riazi_fit"] is not None and any(i["code"] == "DISTILLATION.RECONCILED" for i in rec["issues"])
    assert client.post(f"{API}/calc/distillation/interpolate", json={"curve": noisy}).json()["error"]["code"] == \
        "DISTILLATION.INVALID"
    cuts = client.post(f"{API}/calc/distillation/cuts", json={"project_id": pid, "material_id": "heavy_sour_crude"})
    res = cuts.json()["result"]
    assert len(res["cuts"]) == 7 and len(res["cut_materials"]) == 7
    custom = client.post(f"{API}/calc/distillation/cuts", json={"project_id": pid, "material_id": "light_crude",
                                                                "cuts": [{"name": "Naphtha", "start_c": None,
                                                                          "end_c": 180}]}).json()
    assert custom["result"]["cuts"][0]["name"] == "Naphtha"
    assert client.post(f"{API}/calc/distillation/cuts", json={"project_id": pid}).status_code == 422


def test_thermo_endpoints(client) -> None:
    state = {"components": ["methane", "propane", "n-hexane"], "composition": [0.5, 0.3, 0.2], "temperature": 25,
             "pressure": 2000}
    eos = client.post(f"{API}/calc/thermo/eos", json=state).json()["result"]
    assert eos["z_roots"] and len(eos["phi"]) == 3
    fl = client.post(f"{API}/calc/thermo/flash", json=state).json()["result"]
    assert fl["phase"] == "two-phase" and 0 < fl["beta"] < 1
    ps = client.post(f"{API}/calc/thermo/psat", json={"component": "propane", "temperature": 25}).json()["result"]
    assert ps["psat_Pa"] == pytest.approx(9.5e5, rel=0.02)
    bad = client.post(f"{API}/calc/thermo/eos", json={**state, "composition": [1.0]})
    assert bad.json()["error"]["code"] == "VALIDATION.ERROR"


def test_reaction_endpoints(client) -> None:
    p = client.post(f"{API}/calc/reactions/parse", json={"equation": "CH4 + H2O <=> CO + 3 H2"}).json()["result"]
    assert p["reaction"]["balanced"] and len(p["thermo_at"]) == 4
    b = client.post(f"{API}/calc/reactions/balance", json={"reactants": ["C3H8", "O2"],
                                                           "products": ["CO2", "H2O"]}).json()["result"]
    assert b["reaction"]["equation"] == "C3H8 + 5 O2 -> 3 CO2 + 4 H2O"
    conv = client.post(f"{API}/calc/reactions/conversion", json={
        "inlet": {"CH4": 10, "O2": 25}, "reactions": [{"equation": "CH4 + 2 O2 -> CO2 + 2 H2O", "conversion": 1,
                                                       "key_species": "CH4"}], "t_in_k": 298.15,
        "t_out_k": 298.15}).json()["result"]
    assert conv["duty_kw"] < 0
    eq = client.post(f"{API}/calc/reactions/equilibrium", json={"inlet": {"CO": 1, "H2O": 1},
                                                                 "equations": ["CO + H2O <=> CO2 + H2"],
                                                                 "temperature_k": 1000, "pressure_kpa": 100}).json()
    assert eq["result"]["outlet"]["CO2"] == pytest.approx(0.544, abs=0.01)
    kin = client.post(f"{API}/calc/reactions/kinetic", json={
        "inlet": {"nC4H10": 10}, "laws": [{"equation": "nC4H10 -> iC4H10", "k0": 2, "ea_kj_mol": 0}],
        "temperature_k": 350, "volume_m3": 1, "phase": "liquid", "volumetric_flow_m3_h": 2}).json()["result"]
    assert kin["outlet"]["nC4H10"] == pytest.approx(10 * 0.36788, rel=1e-3)
    hds = client.post(f"{API}/calc/reactions/hds", json={
        "feed_mass_flow": 100000, "feed_sulfur_wt": 1.2, "feed_density": 850, "lhsv": 1.5, "temperature_c": 350,
        "k0": 1.8e10, "ea_kj_mol": 110, "order": 1.5, "feed_nitrogen_wt": 0.02, "k0_hdn": 1e9, "ea_hdn_kj_mol": 110,
        "heat_kj_per_mol_h2": -40}).json()["result"]
    assert hds["mass_balance"]["in"] == pytest.approx(hds["mass_balance"]["out"])
    err = client.post(f"{API}/calc/reactions/balance", json={"reactants": ["H2"], "products": ["O2"]})
    assert err.json()["error"]["code"] == "REACTION.CANNOT_BALANCE"
    hist = client.get(f"{API}/calculations", params={"kind": "reaction.balance"}).json()
    assert hist[0]["status"] == "error"  # failed calculations are recorded too
    assert client.post(f"{API}/calculations/{hist[0]['id']}/rerun").json()["error"]["code"] == \
        "CALCULATION.NOT_RERUNNABLE"


def test_balance_endpoint(client, samples) -> None:
    out = client.post(f"{API}/calc/balance", json={"network": samples.raw["network"]}).json()["result"]
    assert out["closure"]["overall"]["complete"]
    assert out["reconciliation"]["global_test"]["passed"]
    no_rec = client.post(f"{API}/calc/balance", json={"network": samples.raw["network"], "reconcile": False})
    assert "reconciliation" not in no_rec.json()["result"]


def test_export_endpoint(client) -> None:
    sheets = {"results": {"columns": ["a", "b"], "rows": [{"a": "=1+1", "b": 2}]}}
    x = client.post(f"{API}/export", json={"format": "xlsx", "sheets": sheets})
    assert x.headers["content-type"].startswith("application/vnd.openxmlformats")
    c = client.post(f"{API}/export", json={"format": "csv", "sheets": sheets})
    assert c.text.startswith("a,b") and "'=1+1" in c.text
    z = client.post(f"{API}/export", json={"format": "csv", "sheets": {**sheets, "more": sheets["results"]}})
    import zipfile
    assert set(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == {"results.csv", "more.csv"}
    assert client.post(f"{API}/export", json={"filename": "../etc", "sheets": sheets}).status_code == 422
