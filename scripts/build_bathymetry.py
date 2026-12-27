"""Build data/sea_depth.json: Eastern Mediterranean depth grid for travel times.

Source: AWS Terrain Tiles, which include sea-floor depth.
Usage: python scripts/build_bathymetry.py
"""
import json

from common import DATA, elevation
from app.model.quake import keep_main_sea

LAT0, LON0, STEP = 30.8, 19.0, 0.05     # south-west corner, ~5 km cells
ROWS, COLS = 145, 346                   # up to 38.0 N, 36.25 E


def main() -> None:
    depth = []
    for i in range(ROWS):
        depth.append([max(0, round(-elevation(LAT0 + i * STEP, LON0 + j * STEP, z=7))) for j in range(COLS)])
    depth = keep_main_sea(depth)
    path = DATA / "sea_depth.json"
    path.write_text(json.dumps({"lat0": LAT0, "lon0": LON0, "step": STEP, "depth_m": depth},
                               separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {ROWS}x{COLS} grid, {sum(d > 0 for r in depth for d in r)} sea cells, "
          f"deepest {max(map(max, depth))} m, to {path}")


if __name__ == "__main__":
    main()
