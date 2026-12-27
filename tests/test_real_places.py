"""Checks on the real data files: catches a bad data build, which unit tests cannot."""
import pytest

from app import data
from app.model.geo import load_coastline
from app.model.quake import Quake, analyze_quake
from app.model.risk import RiskLevel, assess

TOWNS = {s.name: s for s in data.settlements() if s.dist_to_coast_km < 30}


@pytest.mark.parametrize("name, lat, lon", [
    ("Bat Galim, Haifa", 32.8345, 34.9790), ("Gordon beach, Tel Aviv", 32.0830, 34.7675),
    ("Ashkelon marina", 31.6830, 34.5560), ("Acre old port", 32.9195, 35.0680),
    ("Dor beach", 32.6170, 34.9160), ("Nahariya beach", 33.0060, 35.0870)])
def test_known_beaches_are_on_the_coast(name, lat, lon):
    assert load_coastline(data.DATA / "coastline_med.csv").distance_km(lat, lon) < 0.3


@pytest.mark.parametrize("name, population", [("חיפה", 290306), ("נהריה", 63947), ("בת ים", 128465)])
def test_official_population(name, population):
    assert TOWNS[name].population == population


@pytest.mark.parametrize("name", ["תל אביב–יפו", "חיפה", "בת ים", "נתניה", "אשדוד"])
def test_coastal_city_is_never_fully_safe_in_an_8m_wave(name):
    a = assess(TOWNS[name], 8)
    assert a.level in (RiskLevel.PARTIAL, RiskLevel.EVACUATE_NOW) and a.evacuees > 0


def test_jerusalem_is_safe():
    jerusalem = next(s for s in data.settlements() if s.name == "ירושלים")
    assert assess(jerusalem, 30).level == RiskLevel.SAFE


def test_travel_time_of_the_1956_aegean_tsunami():
    # published travel times: about 2.1 h to Haifa and 2.2 h to Tel Aviv
    r = analyze_quake(Quake(36.7, 25.8, 7.7, 25), data.sea_grid(), [(32.83, 34.97), (32.08, 34.76)])
    assert r["arrival_min"][0] == pytest.approx(126, rel=0.15)
    assert r["arrival_min"][1] == pytest.approx(132, rel=0.15)


@pytest.mark.parametrize("name, lat, lon", [
    ("Dead Sea", 31.5, 35.5), ("Jordan Valley", 32.5, 35.5), ("Sea of Galilee", 32.8, 35.6)])
def test_land_below_sea_level_is_not_sea(name, lat, lon):
    # 40-100 km from the Mediterranean and not above 6.5: the official table says no message
    r = analyze_quake(Quake(lat, lon, 6.3, 10), data.sea_grid(), [(32.08, 34.76)])
    assert r["inland_km"] > 40 and r["threat"] == "none"
