"""Earthquake -> tsunami scenario for the Israeli Mediterranean coast.

This does NOT predict earthquakes (nobody can). Given an earthquake that already
happened (or a what-if one) it estimates three things:

1. Threat level  - the official ICG/NEAMTWS decision matrix for the Mediterranean
                   (Tinti et al. 2012, NHESS 12, 843, Table 2).
2. Arrival time  - shallow-water wave speed sqrt(g * depth), shortest path over a
                   sea-depth grid (Dijkstra).
3. Wave height   - empirical relation of Abe (1989): log10 H = Mw - log10 R - 5.55,
                   capped at log10 H = 0.5 Mw - 3.30. Developed for Japan, so the
                   result is an order of magnitude and is always given as a range.

Not covered: landslide tsunamis (can arrive within minutes) and wave amplification
in bays and harbours.
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from app.model.geo import distance_km

G = 9.81
MIN_DEPTH_M = 10.0       # the 5 km grid cannot resolve shallower water
MAX_SNAP_KM = 100.0      # matrix: no message for epicentres > 100 km inland
EARLY_FACTOR = 0.9       # checked against the 1956 Aegean tsunami the model is 4-8% late: warn earlier
RANGE_FACTOR = 2.0       # Abe: local maximum is about twice the mean


class Threat(str, Enum):
    NONE = "none"
    INFORMATION = "information"
    ADVISORY = "advisory"
    WATCH = "watch"


@dataclass(frozen=True)
class Quake:
    lat: float
    lon: float
    magnitude: float
    depth_km: float


def threat_level(magnitude: float, depth_km: float, inland_km: float, distance_to_coast_km: float) -> Threat:
    """NEAMTWS decision matrix, Mediterranean.

    inland_km: how far the epicentre is from the sea (0 = offshore).
    distance_to_coast_km: epicentre to the Israeli coast.
    """
    if magnitude <= 5.5 or inland_km > 100:
        return Threat.NONE
    if depth_km >= 100:
        return Threat.INFORMATION
    if magnitude <= 6.5 and inland_km > 40:
        return Threat.NONE
    band = 0 if distance_to_coast_km <= 100 else 1 if distance_to_coast_km <= 400 else 2
    i, a, w = Threat.INFORMATION, Threat.ADVISORY, Threat.WATCH
    if magnitude <= 6.0:
        return (a, i, i)[band]
    if magnitude <= 6.5:
        return (w, a, i)[band]
    if magnitude <= 7.0:
        return (w, w, a)[band]
    return w


def wave_height_range(magnitude: float, distance_km_: float) -> tuple[float, float]:
    """(low, high) wave height at the coast in metres."""
    mean = 10 ** min(magnitude - math.log10(max(distance_km_, 1.0)) - 5.55, 0.5 * magnitude - 3.30)
    return mean / RANGE_FACTOR, mean * RANGE_FACTOR


class SeaGrid:
    # 16 directions keep the path-length error of a grid search below ~3%
    MOVES = [(a, b) for a in range(-2, 3) for b in range(-2, 3) if math.gcd(a, b) == 1]

    def __init__(self, lat0: float, lon0: float, step: float, depth_m: list[list[float]]):
        self.lat0, self.lon0, self.step, self.depth = lat0, lon0, step, depth_m
        self.rows, self.cols = len(depth_m), len(depth_m[0])

    def contains(self, lat: float, lon: float) -> bool:
        return (0 <= (lat - self.lat0) / self.step <= self.rows - 1
                and 0 <= (lon - self.lon0) / self.step <= self.cols - 1)

    def _pos(self, i: int, j: int) -> tuple[float, float]:
        return self.lat0 + i * self.step, self.lon0 + j * self.step

    def nearest_sea(self, lat: float, lon: float) -> tuple[int, int, float]:
        """Closest sea cell (row, col, km)."""
        ci, cj = round((lat - self.lat0) / self.step), round((lon - self.lon0) / self.step)
        best = (0, 0, float("inf"))
        r = 0
        while r <= max(self.rows, self.cols):
            if best[2] < (r - 1) * self.step * 85:   # one ring is at least ~85 km per degree wide
                break
            for i in range(ci - r, ci + r + 1):
                for j in range(cj - r, cj + r + 1):
                    if max(abs(i - ci), abs(j - cj)) == r and 0 <= i < self.rows and 0 <= j < self.cols \
                            and self.depth[i][j] > 0:
                        km = distance_km(lat, lon, *self._pos(i, j))
                        if km < best[2]:
                            best = (i, j, km)
            r += 1
        return best

    def travel_minutes(self, i0: int, j0: int) -> list[list[float]]:
        """Minutes for the first wave to reach every sea cell from cell (i0, j0)."""
        inf = float("inf")
        t = [[inf] * self.cols for _ in range(self.rows)]
        slow = [[60 / math.sqrt(G * max(d, MIN_DEPTH_M)) if d > 0 else 0 for d in row] for row in self.depth]
        # metres per move, by row (longitude cells shrink to the north)
        size = []
        for i in range(self.rows):
            dy = self.step * 111195
            dx = dy * math.cos(math.radians(self.lat0 + i * self.step))
            size.append([math.hypot(a * dy, b * dx) for a, b in self.MOVES])
        t[i0][j0] = 0.0
        queue = [(0.0, i0, j0)]
        while queue:
            now, i, j = heapq.heappop(queue)
            if now > t[i][j]:
                continue
            for (a, b), metres in zip(self.MOVES, size[i]):
                y, x = i + a, j + b
                if not (0 <= y < self.rows and 0 <= x < self.cols) or not slow[y][x]:
                    continue
                if abs(a) + abs(b) > 1 and not (slow[i + int(a / 2)][j + int(b / 2)]
                                                and slow[y - int(a / 2)][x - int(b / 2)]):
                    continue   # a long move must not jump over land
                new = now + metres * (slow[i][j] + slow[y][x]) / 2 / 3600
                if new < t[y][x]:
                    t[y][x] = new
                    heapq.heappush(queue, (new, y, x))
        return t


def keep_main_sea(depth: list[list[int]]) -> list[list[int]]:
    """Keep only the largest connected body of water (flood fill) and turn the rest into land.

    "Below sea level" is not the same as "sea": the Dead Sea, the Jordan Valley and the
    Sea of Galilee are below zero but a wave cannot travel from them to the Mediterranean.
    """
    rows, cols = len(depth), len(depth[0])
    main: set[tuple[int, int]] = set()
    seen: set[tuple[int, int]] = set()
    for start in ((i, j) for i in range(rows) for j in range(cols)):
        if start in seen or depth[start[0]][start[1]] <= 0:
            continue
        body, stack = {start}, [start]
        while stack:
            i, j = stack.pop()
            for y in range(max(0, i - 1), min(rows, i + 2)):
                for x in range(max(0, j - 1), min(cols, j + 2)):
                    if depth[y][x] > 0 and (y, x) not in body:
                        body.add((y, x))
                        stack.append((y, x))
        seen |= body
        if len(body) > len(main):
            main = body
    return [[d if (i, j) in main else 0 for j, d in enumerate(row)] for i, row in enumerate(depth)]


def load_sea_grid(path: str | Path) -> SeaGrid:
    with open(path, encoding="utf-8") as f:
        g = json.load(f)
    return SeaGrid(g["lat0"], g["lon0"], g["step"], g["depth_m"])


def analyze_quake(q: Quake, grid: SeaGrid, coast_points: list[tuple[float, float]]) -> dict:
    """Threat, wave height range and earliest arrival time (minutes) at each coast point."""
    if not grid.contains(q.lat, q.lon):
        raise ValueError("epicentre is outside the Eastern Mediterranean model area")
    i, j, inland_km = grid.nearest_sea(q.lat, q.lon)
    if inland_km < grid.step * 111:   # inside one grid cell: treat as offshore
        inland_km = 0.0
    coast_km = min(distance_km(q.lat, q.lon, la, lo) for la, lo in coast_points)
    threat = threat_level(q.magnitude, q.depth_km, inland_km, coast_km)
    out = {"threat": threat.value, "inland_km": round(inland_km, 1), "distance_km": round(coast_km),
           "wave_low_m": 0.0, "wave_high_m": 0.0, "arrival_min": None}
    if threat is Threat.NONE or q.depth_km >= 100:
        return out
    low, high = wave_height_range(q.magnitude, coast_km)
    out["wave_low_m"], out["wave_high_m"] = round(low, 2), round(high, 2)
    t = grid.travel_minutes(i, j)
    cells: dict = {}
    arrival = []
    for la, lo in coast_points:
        key = (round(la / grid.step), round(lo / grid.step))
        if key not in cells:
            y, x, _ = grid.nearest_sea(la, lo)
            cells[key] = t[y][x]
        arrival.append(None if math.isinf(cells[key]) else round(cells[key] * EARLY_FACTOR, 1))
    out["arrival_min"] = arrival
    return out
