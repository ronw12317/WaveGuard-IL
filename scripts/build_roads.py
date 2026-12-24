"""Build data/roads_il.json: main roads along the Mediterranean coastal strip.

Needs internet (downloads are cached in data/raw):
  - roads:     OpenStreetMap via Overpass (motorway, trunk, primary, secondary)
  - elevation: AWS Terrain Tiles
  - coast:     data/coastline_med.csv (scripts/build_coastline.py)
Usage: python scripts/build_roads.py
"""
import json

from common import DATA, elevation, overpass
from app.model.geo import load_coastline

BBOX = "31.55,34.40,33.10,35.45"   # south, west, north, east
LAT_MIN, LAT_MAX = 31.55, 33.10
MAX_KM = 30.0                      # keep only nodes this close to the coast
QUERY = f"""[out:json][timeout:240];
way["highway"~"^(motorway|trunk|primary|secondary)(_link)?$"]({BBOX});
out geom;"""


def main() -> None:
    coast = load_coastline(DATA / "coastline_med.csv")
    ways_in = [e for e in overpass("roads", QUERY) if e["type"] == "way" and e.get("geometry")]
    print(f"Got {len(ways_in)} road ways. Computing elevation (first run downloads tiles)...")
    out, node_info = [], {}

    def flush(el, run):
        if len(run) >= 2:
            tags = el.get("tags", {})
            out.append({"id": el["id"], "name": tags.get("name:he") or tags.get("name", ""),
                        "ref": tags.get("ref", ""), "hw": tags["highway"],
                        "br": 0 if tags.get("bridge", "no") == "no" else 1, "n": run})

    for k, el in enumerate(ways_in, 1):
        run = []
        for nid, g in zip(el["nodes"], el["geometry"]):
            if g is None:
                flush(el, run)
                run = []
                continue
            lat, lon = g["lat"], g["lon"]
            if nid not in node_info:
                d = coast.distance_km(lat, lon)
                ok = d <= MAX_KM and LAT_MIN <= lat <= LAT_MAX
                node_info[nid] = [nid, round(lat, 5), round(lon, 5),
                                  round(elevation(lat, lon), 1), round(d, 2)] if ok else None
            if node_info[nid]:
                run.append(node_info[nid])
            else:
                flush(el, run)
                run = []
        flush(el, run)
        if k % 5000 == 0:
            print(f"  {k}/{len(ways_in)}")

    path = DATA / "roads_il.json"
    path.write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(out)} road pieces ({sum(len(w['n']) for w in out)} nodes) to {path}")


if __name__ == "__main__":
    main()
