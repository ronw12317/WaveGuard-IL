"""Shared download helpers for the data build scripts (need internet)."""
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.model.geo import decode_terrarium, latlon_to_tile  # noqa: E402

DATA = ROOT / "data"
RAW = DATA / "raw"
HEADERS = {"User-Agent": "WaveGuard-IL/0.2 (student project)", "Accept": "*/*"}
MIRRORS = ["https://overpass-api.de/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter"]
TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
_tiles: dict = {}


def fetch(url: str, data: bytes | None = None, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, data=data, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def cached(name: str, download) -> bytes:
    """Return data/raw/<name>, calling download() only the first time. Delete the file to refresh."""
    f = RAW / name
    if not f.exists():
        content = download()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + ".part")   # never leave a half-written file in the cache
        tmp.write_bytes(content)
        tmp.replace(f)
    return f.read_bytes()


def overpass(name: str, query: str) -> list[dict]:
    """Run an Overpass query (cached as data/raw/<name>.json) and return its elements."""
    def download() -> bytes:
        body, last = urllib.parse.urlencode({"data": query}).encode(), None
        for attempt in range(3):
            for url in MIRRORS:
                try:
                    print(f"Querying {url} for {name} (attempt {attempt + 1})...")
                    raw = fetch(url, body)
                    if not json.loads(raw).get("elements"):
                        raise ValueError("empty answer")
                    return raw
                except Exception as e:  # network / 5xx / HTML error page: try the next mirror
                    last = e
                    print(f"  failed: {e}")
            time.sleep(15)
        raise SystemExit(f"Overpass unavailable, try again in a few minutes: {last}")
    return json.loads(cached(name + ".json", download))["elements"]


def elevation(lat: float, lon: float, z: int = 12) -> float:
    """Ground elevation (m) from AWS Terrain Tiles; over sea it is the (negative) sea floor."""
    x, y, px, py = latlon_to_tile(lat, lon, z)
    if (z, x, y) not in _tiles:
        raw = cached(f"tiles/{z}_{x}_{y}.png", lambda: fetch(TILE_URL.format(z=z, x=x, y=y), timeout=60))
        _tiles[(z, x, y)] = Image.open(io.BytesIO(raw)).convert("RGB")
    r, g, b = _tiles[(z, x, y)].getpixel((min(int(px), 255), min(int(py), 255)))
    return decode_terrarium(r, g, b)
