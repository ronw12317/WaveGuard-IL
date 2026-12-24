"""Simple, transparent tsunami risk model (bathtub + estimated run-up).

NOT a hydrodynamic simulation. Assumptions are explicit and configurable
so they can be explained and challenged.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class RiskLevel(str, Enum):
    EVACUATE_NOW = "evacuate_now"   # at least half of the built-up area is under water
    PARTIAL = "partial"             # some of the built-up area is under water
    STANDBY = "standby"             # dry, but close to the water level
    SAFE = "safe"
    NOT_COVERED = "not_covered"     # Red Sea coast: outside this (Mediterranean) model


@dataclass(frozen=True)
class Settlement:
    name: str
    lat: float
    lon: float
    elevation_m: float
    dist_to_coast_km: float
    population: int | None = None   # None = no official figure, never shown as 0
    # (elevation, distance to coast) of ~100 m grid cells of the residential area
    samples: tuple[tuple[float, float], ...] = ()
    id: str = ""


@dataclass(frozen=True)
class ModelConfig:
    runup_factor: float = 2.0        # run-up height ~ factor * coastal wave height
    decay_m_per_km: float = 3.0      # water level lost per km inland
    standby_margin_m: float = 5.0    # buffer above flood level -> standby
    full_evacuation_share: float = 0.5   # flooded share that turns "partial" into "evacuate now"
    red_sea_lat: float = 29.7        # settlements south of this face the Red Sea


@dataclass(frozen=True)
class Assessment:
    settlement: Settlement
    flood_level_m: float             # highest estimated water level in the settlement
    level: RiskLevel
    flooded_share: float = 0.0       # 0..1 of the built-up area
    evacuees: int | None = 0         # None = population unknown


MAX_WAVE_HEIGHT_M = 30.0


def validate_wave_height(wave_height_m: float) -> None:
    if wave_height_m is None or wave_height_m != wave_height_m:  # None / NaN
        raise ValueError("wave_height_m is required")
    if wave_height_m < 0:
        raise ValueError("wave_height_m must be >= 0")
    if wave_height_m > MAX_WAVE_HEIGHT_M:
        raise ValueError(f"wave_height_m must be <= {MAX_WAVE_HEIGHT_M}")


def flood_level_at(wave_height_m: float, dist_km: float, cfg: ModelConfig) -> float:
    """Estimated water height above sea level at a given distance inland."""
    runup = wave_height_m * cfg.runup_factor
    return max(0.0, runup - dist_km * cfg.decay_m_per_km)


def assess(s: Settlement, wave_height_m: float, cfg: ModelConfig = ModelConfig()) -> Assessment:
    if s.lat < cfg.red_sea_lat:
        return Assessment(s, 0.0, RiskLevel.NOT_COVERED)
    points = s.samples or ((s.elevation_m, s.dist_to_coast_km),)
    flooded, near, top = 0, False, 0.0
    for elev, dist in points:
        level_m = flood_level_at(wave_height_m, dist, cfg)
        if level_m <= 0:
            continue
        top = max(top, level_m)
        if elev < level_m:
            flooded += 1
        elif elev < level_m + cfg.standby_margin_m:
            near = True
    share = flooded / len(points)
    if share >= cfg.full_evacuation_share:
        risk = RiskLevel.EVACUATE_NOW
    elif flooded:
        risk = RiskLevel.PARTIAL
    elif near:
        risk = RiskLevel.STANDBY
    else:
        risk = RiskLevel.SAFE
    # assumes residents are spread evenly over the built-up area
    evacuees = 0 if not flooded else None if s.population is None else round(s.population * share)
    return Assessment(s, round(top, 2), risk, round(share, 3), evacuees)


def assess_all(settlements: list[Settlement], wave_height_m: float,
               cfg: ModelConfig = ModelConfig()) -> list[Assessment]:
    validate_wave_height(wave_height_m)
    return [assess(s, wave_height_m, cfg) for s in settlements]


def load_settlements(path: str | Path, samples_path: str | Path | None = None) -> list[Settlement]:
    samples: dict[str, list[tuple[float, float]]] = defaultdict(list)
    if samples_path is not None:
        with open(samples_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                samples[r["settlement_id"]].append((float(r["elevation_m"]), float(r["dist_to_coast_km"])))
    out: list[Settlement] = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out.append(Settlement(
                name=row["name"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                elevation_m=float(row["elevation_m"]),
                dist_to_coast_km=float(row["dist_to_coast_km"]),
                population=int(row["population"]) if row.get("population") else None,
                id=row.get("id", ""),
                samples=tuple(samples.get(row.get("id", ""), ())),
            ))
    return out
