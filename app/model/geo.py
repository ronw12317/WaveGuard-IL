"""Geo helpers: coast distance and elevation decoding (Terrarium tiles)."""
from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path

R_KM = 6371.0088


def decode_terrarium(r: int, g: int, b: int) -> float:
    """Terrarium PNG pixel -> elevation in meters (negative = below sea level)."""
    return (r * 256 + g + b / 256) - 32768


def latlon_to_tile(lat: float, lon: float, z: int) -> tuple[int, int, float, float]:
    """Return tile x, y and the fractional pixel position (0..256) inside it."""
    n = 2 ** z
    xf = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    yf = (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n
    return int(xf), int(yf), (xf - int(xf)) * 256, (yf - int(yf)) * 256


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat, dlon = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * R_KM * math.asin(math.sqrt(h))


def _to_xy_km(lat: float, lon: float, lat0: float) -> tuple[float, float]:
    x = math.radians(lon) * R_KM * math.cos(math.radians(lat0))
    y = math.radians(lat) * R_KM
    return x, y


def dist_to_polyline_km(lat: float, lon: float, line: list[tuple[float, float]]) -> float:
    """Shortest distance (km) from a point to a polyline of (lat, lon) points."""
    if len(line) < 2:
        raise ValueError("polyline needs at least 2 points")
    px, py = _to_xy_km(lat, lon, lat)
    best = float("inf")
    for (la1, lo1), (la2, lo2) in zip(line, line[1:]):
        ax, ay = _to_xy_km(la1, lo1, lat)
        bx, by = _to_xy_km(la2, lo2, lat)
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
        cx, cy = ax + t * dx, ay + t * dy
        best = min(best, math.hypot(px - cx, py - cy))
    return best


class Coastline:
    """Distance to a detailed coastline made of several lines.

    Segments are bucketed into latitude bands, so a query only looks at nearby
    segments instead of all of them (the real coast has thousands).
    """
    BAND_DEG = 0.02

    def __init__(self, lines: list[list[tuple[float, float]]]):
        self._bands: dict[int, list] = defaultdict(list)
        for line in lines:
            for a, b in zip(line, line[1:]):
                lo, hi = sorted((self._band(a[0]), self._band(b[0])))
                for k in range(lo, hi + 1):
                    self._bands[k].append((a, b))
        if not self._bands:
            raise ValueError("coastline is empty")
        self._min, self._max = min(self._bands), max(self._bands)

    def _band(self, lat: float) -> int:
        return math.floor(lat / self.BAND_DEG)

    def distance_km(self, lat: float, lon: float) -> float:
        band_km = math.radians(self.BAND_DEG) * R_KM
        k0, best, step = self._band(lat), float("inf"), 0
        while k0 - step >= self._min or k0 + step <= self._max:
            # everything `step` bands away is at least (step - 1) bands distant
            if (step - 1) * band_km > best:
                break
            for k in {k0 - step, k0 + step}:
                for a, b in self._bands.get(k, ()):
                    best = min(best, dist_to_polyline_km(lat, lon, [a, b]))
            step += 1
        return best


def load_coastline(path: str | Path) -> Coastline:
    lines: dict[str, list[tuple[float, float]]] = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            lines[r["line_id"]].append((float(r["lat"]), float(r["lon"])))
    return Coastline(list(lines.values()))


def point_in_ring(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    """Ray casting; ring is a list of (lat, lon)."""
    inside = False
    for (la1, lo1), (la2, lo2) in zip(ring, ring[1:] + ring[:1]):
        if (la1 > lat) != (la2 > lat) and lon < (lo2 - lo1) * (lat - la1) / (la2 - la1) + lo1:
            inside = not inside
    return inside
