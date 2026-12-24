from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import data, usgs
from app.model.quake import Quake, analyze_quake
from app.model.risk import RiskLevel, assess_all
from app.model.roads import analyze_roads

COASTAL_KM = 3.0   # settlements this close to the sea get an arrival time

app = FastAPI(title="WaveGuard IL", version="0.2.0")
app.add_middleware(GZipMiddleware, minimum_size=2000)


class ScenarioIn(BaseModel):
    wave_height_m: float = Field(..., description="Expected wave height at the coast, meters")


class QuakeIn(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    magnitude: float = Field(..., ge=0, le=9.5, description="Moment magnitude (Mw)")
    depth_km: float = Field(..., ge=0, le=700)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/settlements")
def settlements():
    return [{"id": s.id, "name": s.name, "lat": s.lat, "lon": s.lon, "elevation_m": s.elevation_m,
             "dist_to_coast_km": s.dist_to_coast_km, "population": s.population} for s in data.settlements()]


@app.post("/scenarios/analyze")
def analyze(scenario: ScenarioIn):
    """Settlements by risk level, with the estimated number of people to evacuate."""
    try:
        results = assess_all(data.settlements(), scenario.wave_height_m)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    groups = {lvl.value: [] for lvl in RiskLevel}
    for a in results:
        s = a.settlement
        groups[a.level.value].append(
            {"id": s.id, "name": s.name, "lat": s.lat, "lon": s.lon, "elevation_m": s.elevation_m,
             "flood_level_m": a.flood_level_m, "flooded_share": a.flooded_share,
             "population": s.population, "evacuees": a.evacuees})
    return {"wave_height_m": scenario.wave_height_m,
            "evacuees_total": sum(a.evacuees or 0 for a in results),
            "unknown_population": sum(a.evacuees is None for a in results), **groups}


@app.post("/scenarios/roads")
def roads(scenario: ScenarioIn):
    """Flooded roads, open evacuation corridors, cut-off roads and police block points."""
    try:
        return analyze_roads(data.roads(), scenario.wave_height_m, places=data.settlements())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Road data not built. Run: python scripts/build_roads.py")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.post("/scenarios/earthquake")
def earthquake(q: QuakeIn):
    """Tsunami threat, wave height range and arrival times for an earthquake that already happened."""
    coastal = [s for s in data.settlements() if s.dist_to_coast_km <= COASTAL_KM]
    try:
        r = analyze_quake(Quake(q.lat, q.lon, q.magnitude, q.depth_km), data.sea_grid(),
                          [(s.lat, s.lon) for s in coastal])
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    minutes = r.pop("arrival_min") or []
    arrivals = [{"id": s.id, "name": s.name, "minutes": m} for s, m in zip(coastal, minutes) if m is not None]
    return {**r, "arrivals": sorted(arrivals, key=lambda a: a["minutes"])}


@app.get("/earthquakes/recent")
def recent_earthquakes():
    """Last 30 days, M4+, Eastern Mediterranean (USGS)."""
    try:
        return usgs.recent()
    except (OSError, ValueError, KeyError):
        raise HTTPException(status_code=503, detail="USGS feed unavailable")


# Serve the map UI at / (must be registered after the API routes)
app.mount("/", StaticFiles(directory=data.ROOT / "web", html=True), name="web")
