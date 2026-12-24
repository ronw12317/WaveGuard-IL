# WaveGuard IL

Decision-support demo for tsunami scenarios on Israel's Mediterranean coast (Hebrew UI).
Given a wave height, or an earthquake that already happened, it shows which settlements to
evacuate, roughly how many people, which roads are flooded, which stay open, and where to block traffic.

> Student demo, not an official system. Simplified bathtub + run-up model, not a hydrodynamic simulation.
> It does not predict earthquakes.

## Run (Windows PowerShell)
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    python -m uvicorn app.api.main:app     # map: http://127.0.0.1:8000  API docs: /docs
    python scripts/run_scenario.py 8       # same model in the terminal
    python -m pytest

macOS / Linux: activate with `source .venv/bin/activate`.

## Features
- Risk level per settlement by the flooded share of its built-up area:
  evacuate now (50%+), partial, standby, safe, not covered (Red Sea)
- Estimated number of residents to evacuate (CBS population, end of 2022)
- Flooded roads, open corridors that really lead inland, cut-off roads, police block points
- Earthquake scenario: official NEAMTWS threat level, arrival time per settlement, wave height range
- Recent earthquakes from USGS

## API
- `POST /scenarios/analyze` settlements by risk level and evacuee estimate
- `POST /scenarios/roads` flooded roads, corridors, cut-off roads, block points
- `POST /scenarios/earthquake` threat, wave height range, arrival times
- `GET /earthquakes/recent`, `GET /settlements`, `GET /health`

## Code map
- `app/model/` pure logic: `risk.py`, `roads.py`, `quake.py`, `geo.py`
- `app/api/main.py` HTTP layer, `app/data.py` data loading, `app/usgs.py` live feed
- `web/` map UI (Leaflet, no build step); `help.mp4` is the narrated tour behind the help button
- `scripts/` data build, `tests/` unit tests and checks on real places

## Rebuilding the data (optional, needs internet)
The built files are already in `data/`. Order matters:

    python scripts/build_coastline.py
    python scripts/build_settlements.py
    python scripts/build_roads.py
    python scripts/build_bathymetry.py

Downloads are cached in `data/raw`; delete a file there to refresh it.

## Main limitations
- Run-up factor (2.0) and inland decay (3 m per km) are assumptions, not calibrated values
- Elevation is ~30 m resolution; residents are assumed evenly spread; beach visitors are not counted
- Wave height from an earthquake is an order of magnitude; landslide tsunamis are not covered
- Red Sea coast is not modelled; road direction and capacity are ignored

## Sources
OpenStreetMap contributors (ODbL), Israel CBS, AWS Terrain Tiles, USGS.
Decision matrix: [Tinti et al. 2012](https://nhess.copernicus.org/articles/12/843/2012/).
Wave height: [Abe 1989](https://repository.dl.itc.u-tokyo.ac.jp/records/32809).
