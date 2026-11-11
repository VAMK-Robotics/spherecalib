import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from spherecalib.app import create_app
from spherecalib.synthetic import generate, to_rapid_array

BASE = "https://192.168.125.1:443"


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "config.json", tmp_path / "results")
    return TestClient(app)


def test_config_autosave_and_password_mask(client, tmp_path):
    r = client.put("/api/config", json={"sphere": {"probe_tip_diameter_mm": 3.0}})
    assert r.status_code == 200
    assert r.json()["controller"]["password"] == ""
    saved = json.loads((tmp_path / "config.json").read_text())
    assert saved["sphere"]["probe_tip_diameter_mm"] == 3.0
    assert saved["controller"]["password"] == "robotics"  # empty password in PUT keeps the stored one
    client.put("/api/config", json={"controller": {"password": ""}})
    assert json.loads((tmp_path / "config.json").read_text())["controller"]["password"] == "robotics"
    assert client.put("/api/config", json={"controller": {"https_port": 0}}).status_code == 422


def test_demo_calc_save_and_history(client):
    client.put("/api/config", json={"sphere": {"approx_center": [800, 0, 400]}})
    ds = client.post("/api/data/demo", json={"seed": 3}).json()
    assert ds["count"] == 25
    truth = ds["demo_truth"]
    client.put("/api/config", json={"sphere": {"known_center": truth["center"]}})
    res = client.post("/api/calc", json={"mode": "tcp", "excluded": truth["outlier_indices"]}).json()
    assert abs(res["tcp"][2] - truth["tcp"][2]) < 0.05
    rid = client.post("/api/results").json()["id"]
    assert client.get("/api/results").json()[0]["id"] == rid
    loaded = client.post(f"/api/results/{rid}/load").json()
    assert loaded["dataset"]["count"] == 25


def _symbol(value):
    return {"_links": {}, "state": [{"_type": "rap-data", "value": value}]}


@respx.mock
def test_read_from_robot(client):
    probe, tool0, td = generate(center=(800, 0, 400))
    respx.get(f"{BASE}/rw/system").mock(return_value=httpx.Response(
        200, json={"state": [{"_type": "sys-system", "name": "IRB_TEST", "rwversion": "7.15"}]}))
    respx.get(f"{BASE}/rw/rapid/symbol/RAPID/T_ROB1/CalibData/pProbe_A/data").mock(
        return_value=httpx.Response(200, json=_symbol(to_rapid_array(probe))))
    respx.get(f"{BASE}/rw/rapid/symbol/RAPID/T_ROB1/CalibData/pTool0_A/data").mock(
        return_value=httpx.Response(200, json=_symbol(to_rapid_array(tool0))))
    respx.get(f"{BASE}/rw/rapid/symbol/RAPID/T_ROB1/CalibData/tProbe/data").mock(
        return_value=httpx.Response(200, json=_symbol(td.to_rapid())))
    respx.get(f"{BASE}/logout").mock(return_value=httpx.Response(204))
    client.put("/api/config", json={"sphere": {"approx_center": [800, 0, 400]}})
    r = client.post("/api/data/read")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["count"] == 25 and d["empty_count"] == 5
    assert d["controller_info"]["name"] == "IRB_TEST"
    assert d["tooldata"]["trans"] == [1.0, -0.5, 180.0]


@respx.mock
def test_read_auth_error(client):
    respx.get(f"{BASE}/rw/system").mock(return_value=httpx.Response(401))
    respx.get(f"{BASE}/rw/rapid/symbol/RAPID/T_ROB1/CalibData/pProbe_A/data").mock(
        return_value=httpx.Response(401))
    r = client.post("/api/data/read")
    assert r.status_code == 502
    assert "Authentication" in r.json()["detail"]
