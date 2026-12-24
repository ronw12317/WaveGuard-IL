"""Recent Eastern Mediterranean earthquakes from the public USGS feed."""
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
CACHE_SECONDS = 60
_cache: tuple[float, list[dict]] | None = None


def parse(feed: dict) -> list[dict]:
    out = []
    for f in feed["features"]:
        lon, lat, depth = f["geometry"]["coordinates"]
        p = f["properties"]
        if p.get("mag") is None:
            continue
        out.append({"lat": lat, "lon": lon, "depth_km": max(0.0, depth or 0.0), "magnitude": p["mag"],
                    "place": p.get("place") or "", "time_ms": p["time"]})
    return out


def recent(days: int = 30, min_magnitude: float = 4.0) -> list[dict]:
    """Newest first. Raises OSError / ValueError when the feed is unavailable."""
    global _cache
    if _cache and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    start = datetime.now(timezone.utc) - timedelta(days=days)
    query = urllib.parse.urlencode({
        "format": "geojson", "orderby": "time", "limit": 30, "minmagnitude": min_magnitude,
        "starttime": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "minlatitude": 30.8, "maxlatitude": 38, "minlongitude": 19, "maxlongitude": 36.25})
    req = urllib.request.Request(f"{URL}?{query}", headers={"User-Agent": "WaveGuard-IL/0.2"})
    with urllib.request.urlopen(req, timeout=10) as r:
        quakes = parse(json.load(r))
    _cache = (time.monotonic(), quakes)
    return quakes
