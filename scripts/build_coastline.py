"""Build data/coastline_med.csv: detailed Mediterranean coastline from OpenStreetMap.

Usage: python scripts/build_coastline.py   (run before the other build scripts)
"""
import csv

from common import DATA, overpass
from app.model.geo import dist_to_polyline_km

QUERY = '[out:json][timeout:120];way["natural"="coastline"](31.2,34.0,33.3,35.3);out geom;'
TOLERANCE_KM = 0.015   # simplification error: at most ~15 m


def simplify(line, tol=TOLERANCE_KM):
    """Douglas-Peucker: drop points that change the line by less than tol."""
    keep, stack = {0, len(line) - 1}, [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        i, d = max(((i, dist_to_polyline_km(*line[i], [line[a], line[b]])) for i in range(a + 1, b)),
                   key=lambda t: t[1])
        if d > tol:
            keep.add(i)
            stack += [(a, i), (i, b)]
    return [line[i] for i in sorted(keep)]


def main() -> None:
    lines = []
    for w in overpass("coastline", QUERY):
        if w["nodes"][0] == w["nodes"][-1]:
            continue   # small islands: not the shore the wave reaches people from
        lines.append(simplify([(p["lat"], p["lon"]) for p in w["geometry"]]))
    path = DATA / "coastline_med.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["line_id", "lat", "lon"])
        for i, line in enumerate(lines):
            out.writerows((i, round(la, 5), round(lo, 5)) for la, lo in line)
    print(f"Wrote {len(lines)} lines, {sum(map(len, lines))} points to {path}")


if __name__ == "__main__":
    main()
