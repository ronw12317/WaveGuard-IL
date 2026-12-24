"""Where the data files live. The API and the CLI both load data from here, so they always agree."""
from functools import lru_cache
from pathlib import Path

from app.model.quake import SeaGrid, load_sea_grid
from app.model.risk import Settlement, load_settlements
from app.model.roads import RoadNetwork, load_roads

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
ROADS = DATA / "roads_il.json"


@lru_cache
def settlements() -> list[Settlement]:
    return load_settlements(DATA / "settlements_il.csv", DATA / "builtup_samples.csv")


@lru_cache
def roads() -> RoadNetwork:
    """Raises FileNotFoundError when scripts/build_roads.py was not run."""
    return load_roads(ROADS)


@lru_cache
def sea_grid() -> SeaGrid:
    return load_sea_grid(DATA / "sea_depth.json")
