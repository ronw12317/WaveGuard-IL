"""Build data/settlements_il.csv and data/builtup_samples.csv.

Sources (needs internet, everything is cached in data/raw):
  - settlements, residential areas, municipal borders: OpenStreetMap (Overpass)
  - population: Israel Central Bureau of Statistics (CBS), settlements file, end of 2022
  - elevation:  AWS Terrain Tiles
  - coast:      data/coastline_med.csv (scripts/build_coastline.py)

A city is not one point: residential areas near the coast are sampled on a ~100 m
grid, so the model can tell which PART of a settlement is under water.
Usage: python scripts/build_settlements.py
"""
import csv
import difflib
import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter

from common import DATA, cached, elevation, fetch, overpass
from app.model.geo import distance_km, load_coastline, point_in_ring

PLACES_Q = """[out:json][timeout:180];
area["ISO3166-1"="IL"][admin_level=2]->.a;
node["place"~"^(city|town|village)$"](area.a);
out;"""
BBOX = "31.55,34.40,33.10,35.30"
HOMES_Q = f"""[out:json][timeout:240];
(way["landuse"="residential"]({BBOX});relation["landuse"="residential"]({BBOX}););
out geom;"""
BORDERS_Q = f"""[out:json][timeout:240];
relation["boundary"="administrative"]["admin_level"="8"]({BBOX});out geom;"""
CBS_URL = "https://www.cbs.gov.il/he/publications/doclib/2019/ishuvim/bycode2022.xlsx"

GRID_DEG = 0.001         # ~100 m
SAMPLE_MAX_KM = 20.5     # a 30 m wave (model maximum) reaches 20 km inland
VILLAGE_RADIUS_KM = 1.5  # homes outside any city border belong to a village this close
FALLBACK_RADIUS_KM = 0.3  # no homes mapped in OSM: sample a disc around the centre instead
MAX_PEOPLE_PER_CELL = 400  # denser than any Israeli city: homes are only partly mapped in OSM
PLACE_RANK = {"city": 0, "town": 1, "village": 2}
CBS_ALIASES = {"בנימינה": "בנימינה-גבעת עדה", "כוכב יאיר צור יגאל": "כוכב יאיר"}  # OSM name -> CBS name


# ---- CBS population -------------------------------------------------------
def read_cbs() -> list[dict]:
    """Minimal .xlsx reader (an xlsx is a zip of XML files), avoids another dependency."""
    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(io.BytesIO(cached("cbs_2022.xlsx", lambda: fetch(CBS_URL))))
    strings = ["".join(t.text or "" for t in si.iter(m + "t"))
               for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    out = []
    for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).find(m + "sheetData"):
        c = {}
        for cell in row:
            v = cell.find(m + "v")
            if v is not None:
                c[re.match("[A-Z]+", cell.get("r"))[0]] = strings[int(v.text)] if cell.get("t") == "s" else v.text
        pop, xy = c.get("M", ""), c.get("T", "")
        if pop.isdigit() and len(xy) in (10, 12):   # population and grid reference present
            half = len(xy) // 2
            scale = 10 ** (6 - half)
            e, n = int(xy[:half]) * scale, int(xy[half:]) * scale
            # Israeli TM grid -> lat/lon, linear approximation (good to ~1 km, enough for matching)
            lat = 31.7344 + (n - 626907) / 110900
            lon = 35.2045 + (e - 219529) / (111320 * math.cos(math.radians(lat)))
            out.append({"name": c["A"], "pop": int(pop), "lat": lat, "lon": lon})
    return out


def norm(name: str) -> str:
    name = re.sub(r"\(.*?\)", "", name).replace("קריית", "קרית")
    return re.sub(r"[^א-ת]", "", name).replace("יי", "י").replace("וו", "ו")


def match_population(places: list[dict], cbs: list[dict]) -> None:
    """Same or similar name AND close location; every CBS row is used at most once."""
    pairs = []
    for i, p in enumerate(places):
        for j, c in enumerate(cbs):
            if abs(p["lat"] - c["lat"]) > 0.08 or abs(p["lon"] - c["lon"]) > 0.09:
                continue
            km = distance_km(p["lat"], p["lon"], c["lat"], c["lon"])
            sim = difflib.SequenceMatcher(None, norm(CBS_ALIASES.get(p["name"], p["name"])), norm(c["name"])).ratio()
            if sim == 1 and km <= 8 or sim >= 0.7 and km <= 3:
                pairs.append((-sim, km, i, j))
    used_p, used_c = set(), set()
    for _, _, i, j in sorted(pairs):
        if i not in used_p and j not in used_c:
            used_p.add(i)
            used_c.add(j)
            places[i]["population"] = cbs[j]["pop"]


# ---- built-up area ---------------------------------------------------------
def rings(el: dict) -> list[list[tuple[float, float]]]:
    """Outer rings of a way / multipolygon (open member ways are joined end to end)."""
    if el["type"] == "way":
        return [[(p["lat"], p["lon"]) for p in el["geometry"]]]
    parts = [[(p["lat"], p["lon"]) for p in m["geometry"] if p] for m in el["members"]
             if m["type"] == "way" and m.get("role") != "inner" and m.get("geometry")]
    out = []
    while parts:
        ring = parts.pop()
        while ring[0] != ring[-1]:
            for k, q in enumerate(parts):
                if q[0] == ring[-1] or q[-1] == ring[-1]:
                    ring += (q if q[0] == ring[-1] else q[::-1])[1:]
                    parts.pop(k)
                    break
            else:
                break
        out.append(ring)
    return out


def grid_points(ring) -> set[tuple[int, int]]:
    """Grid cells whose centre is inside the ring (scan line by line)."""
    cells = set()
    lats = [p[0] for p in ring]
    for i in range(math.ceil(min(lats) / GRID_DEG), math.floor(max(lats) / GRID_DEG) + 1):
        lat = i * GRID_DEG
        xs = sorted((lo2 - lo1) * (lat - la1) / (la2 - la1) + lo1
                    for (la1, lo1), (la2, lo2) in zip(ring, ring[1:] + ring[:1]) if (la1 > lat) != (la2 > lat))
        for a, b in zip(xs[::2], xs[1::2]):
            cells.update((i, j) for j in range(math.ceil(a / GRID_DEG), math.floor(b / GRID_DEG) + 1))
    return cells


def city_owner(border: dict, places: list[dict]) -> int | None:
    """Index of the settlement a municipal border belongs to."""
    rs = rings(border)
    inside = [i for i, p in enumerate(places) if any(point_in_ring(p["lat"], p["lon"], r) for r in rs)]
    if not inside:
        return None
    name = norm(border["tags"].get("name:he", border["tags"].get("name", "")))
    return max(inside, key=lambda i: (norm(places[i]["name"]) == name, places[i]["population"] or 0))


def main() -> None:
    coast = load_coastline(DATA / "coastline_med.csv")
    places = []
    for e in sorted(overpass("places", PLACES_Q), key=lambda e: PLACE_RANK[e["tags"]["place"]]):
        t = e["tags"]
        name = t.get("name:he") or t.get("name") or t.get("name:en")
        duplicate = any(p["name"] == name and distance_km(p["lat"], p["lon"], e["lat"], e["lon"]) < 3
                        for p in places)   # some towns are mapped twice; keep the higher-ranked node
        if name and not duplicate:
            places.append({"id": e["id"], "name": name, "name_en": t.get("name:en", ""),
                           "lat": round(e["lat"], 5), "lon": round(e["lon"], 5), "population": None})
    match_population(places, read_cbs())
    for p in places:
        p["elevation_m"] = round(elevation(p["lat"], p["lon"]), 1)
        p["dist_to_coast_km"] = round(coast.distance_km(p["lat"], p["lon"]), 2)

    print("Sampling residential areas...")
    cells = set()
    for el in overpass("residential", HOMES_Q):
        for r in rings(el):
            if len(r) > 3:
                cells |= grid_points(r)
    owner = {}
    for b in overpass("borders", BORDERS_Q):
        if "מועצה אזורית" in b["tags"].get("name:he", b["tags"].get("name", "")):
            continue   # regional council = many villages, handled by distance below
        i = city_owner(b, places)
        if i is None:
            continue
        area = set().union(*(grid_points(r) for r in rings(b)))
        homes = area & cells
        if (places[i]["population"] or 0) > MAX_PEOPLE_PER_CELL * len(homes):
            # residential areas missing or mostly missing (Givatayim, Tel Aviv): use the whole city area
            homes = area
            cells |= area
        owner.update((c, i) for c in homes)
    samples = []
    for c in cells:
        lat, lon = c[0] * GRID_DEG, c[1] * GRID_DEG
        i = owner.get(c)
        if i is None:
            near = [(distance_km(lat, lon, p["lat"], p["lon"]), k) for k, p in enumerate(places)
                    if abs(p["lat"] - lat) < 0.015 and abs(p["lon"] - lon) < 0.017]
            if not near or min(near)[0] > VILLAGE_RADIUS_KM:
                continue
            i = min(near)[1]
        d = coast.distance_km(lat, lon)
        if d <= SAMPLE_MAX_KM:
            samples.append((places[i]["id"], round(elevation(lat, lon), 1), round(d, 2)))

    sampled = {s[0] for s in samples}
    k = math.ceil(FALLBACK_RADIUS_KM / 0.09)
    for p in places:
        if p["id"] in sampled or p["dist_to_coast_km"] > SAMPLE_MAX_KM:
            continue
        for di in range(-k, k + 1):
            for dj in range(-k, k + 1):
                lat, lon = p["lat"] + di * GRID_DEG, p["lon"] + dj * GRID_DEG
                if distance_km(lat, lon, p["lat"], p["lon"]) <= FALLBACK_RADIUS_KM:
                    samples.append((p["id"], round(elevation(lat, lon), 1), round(coast.distance_km(lat, lon), 2)))

    cols = ["id", "name", "name_en", "lat", "lon", "elevation_m", "dist_to_coast_km", "population"]
    with open(DATA / "settlements_il.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(places)
    with open(DATA / "builtup_samples.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["settlement_id", "elevation_m", "dist_to_coast_km"])
        w.writerows(sorted(samples))
    n = Counter(s[0] for s in samples)
    print(f"Wrote {len(places)} settlements, {len(samples)} built-up samples in {len(n)} settlements")
    print("No CBS population:", sum(p["population"] is None for p in places))
    print("  near coast:", [p["name"] for p in places if p["population"] is None and p["dist_to_coast_km"] < 20])
    print("  near coast without samples:", [p["name"] for p in places if p["dist_to_coast_km"] < 5 and not n[p["id"]]])


if __name__ == "__main__":
    main()
