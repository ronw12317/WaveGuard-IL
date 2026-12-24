from fastapi.testclient import TestClient

from app import data, usgs
from app.api.main import app

client = TestClient(app)


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_analyze_ok():
    r = client.post("/scenarios/analyze", json={"wave_height_m": 8})
    assert r.status_code == 200
    body = r.json()
    assert {"evacuate_now", "partial", "standby", "safe", "not_covered"} <= body.keys()


def test_analyze_negative_is_422():
    assert client.post("/scenarios/analyze", json={"wave_height_m": -2}).status_code == 422


def test_analyze_missing_field_is_422():
    assert client.post("/scenarios/analyze", json={}).status_code == 422


def test_roads_endpoint_404_when_not_built(monkeypatch):
    def missing():
        raise FileNotFoundError
    monkeypatch.setattr(data, "roads", missing)
    assert client.post("/scenarios/roads", json={"wave_height_m": 5}).status_code == 404


def test_roads_endpoint_ok_and_422(monkeypatch):
    from app.model.roads import RoadNetwork, RoadNode, Way
    way = Way(1, "R", "", "primary", (RoadNode(1, 32, 34.75, 2, 0.2), RoadNode(2, 32, 34.76, 40, 1.0),
                                      RoadNode(3, 32, 34.77, 50, 2.0)))
    monkeypatch.setattr(data, "roads", lambda: RoadNetwork([way]))
    r = client.post("/scenarios/roads", json={"wave_height_m": 5})
    assert r.status_code == 200 and "block_points" in r.json()
    assert client.post("/scenarios/roads", json={"wave_height_m": -1}).status_code == 422


QUAKE = {"lat": 34.4, "lon": 32.3, "magnitude": 7.5, "depth_km": 20}


def test_evacuee_total_matches_the_settlements():
    b = client.post("/scenarios/analyze", json={"wave_height_m": 8}).json()
    assert b["evacuees_total"] == sum(s["evacuees"] or 0 for s in b["evacuate_now"] + b["partial"]) > 0
    assert all(s["evacuees"] == 0 for s in b["standby"] + b["safe"] + b["not_covered"])


def test_earthquake_arrivals_sorted():
    b = client.post("/scenarios/earthquake", json=QUAKE).json()
    times = [a["minutes"] for a in b["arrivals"]]
    assert b["threat"] == "watch" and times == sorted(times) and times[0] > 0


def test_earthquake_bad_input_is_422():
    assert client.post("/scenarios/earthquake", json={**QUAKE, "lat": 60}).status_code == 422
    assert client.post("/scenarios/earthquake", json={**QUAKE, "magnitude": 12}).status_code == 422
    assert client.post("/scenarios/earthquake", json={**QUAKE, "depth_km": -1}).status_code == 422


def test_usgs_failure_is_503(monkeypatch):
    def down():
        raise OSError("no network")
    monkeypatch.setattr(usgs, "recent", down)
    assert client.get("/earthquakes/recent").status_code == 503


def test_usgs_parse():
    feed = {"features": [
        {"geometry": {"coordinates": [30.1, 35.2, None]}, "properties": {"mag": 5.1, "place": "x", "time": 7}},
        {"geometry": {"coordinates": [30.1, 35.2, 9]}, "properties": {"mag": None, "place": "y", "time": 8}}]}
    assert usgs.parse(feed) == [{"lat": 35.2, "lon": 30.1, "depth_km": 0.0, "magnitude": 5.1,
                                 "place": "x", "time_ms": 7}]


def test_help_video_is_served_and_seekable():
    page = client.get("/").text
    assert 'id="help"' in page and 'src="help.mp4"' in page
    part = client.get("/help.mp4", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.headers["content-type"] == "video/mp4" and len(part.content) == 100
