"""Road-network analysis for a tsunami scenario.

Given roads (ways made of nodes with elevation and distance to the coast) and a
wave height, decide which road segments are flooded and where police should
block traffic from entering the flooded zone.

Police block point = the nearest junction on the SAFE side of the point where
a road enters the flood zone (so traffic can still be diverted at a junction).

Open corridor = a dry main road that is still connected, by dry roads, to the
inland network. A dry stretch surrounded by water is reported as "cut off".
Driving direction is ignored: in an evacuation police can open both directions.
"""
from __future__ import annotations

import heapq
import json
from dataclasses import dataclass
from pathlib import Path

from app.model.geo import distance_km
from app.model.risk import ModelConfig, flood_level_at, validate_wave_height

_CLASS_RANK = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2}
_PRIORITY = {0: "critical", 1: "high", 2: "medium", 3: "low"}
MAX_JUNCTION_KM = 5.0   # how far along the road we look for a junction
MERGE_RADIUS_KM = 1.0   # block points on the SAME road closer than this are merged
INLAND_KM = 10.0        # a corridor must lead at least this far from the coast
UNNAMED = "כביש ללא שם"


def hw_rank(highway: str) -> int:
    """0 = motorway/trunk, 1 = primary, 2 = secondary, 3 = anything else."""
    return _CLASS_RANK.get(highway.replace("_link", ""), 3)


@dataclass(frozen=True)
class RoadNode:
    id: int
    lat: float
    lon: float
    elev: float
    dist: float  # km to the Mediterranean coast


@dataclass(frozen=True)
class Way:
    id: int
    name: str
    ref: str
    highway: str
    nodes: tuple[RoadNode, ...]
    bridge: bool = False  # bridge decks sit above the terrain the DEM measures

    @property
    def label(self) -> str:
        if self.ref:
            return "כביש " + self.ref.replace(";", "/")
        return self.name or UNNAMED


class RoadNetwork:
    def __init__(self, ways: list[Way]):
        self.ways = list(ways)
        nbrs: dict[int, set[int]] = {}
        for w in self.ways:
            for a, b in zip(w.nodes, w.nodes[1:]):
                nbrs.setdefault(a.id, set()).add(b.id)
                nbrs.setdefault(b.id, set()).add(a.id)
        self._nbrs = nbrs
        self._km: dict[tuple[int, int], float] = {}   # segment lengths never change, compute once

    def is_junction(self, node_id: int) -> bool:
        """3+ distinct neighbours: a real junction, not just a way split in two."""
        return len(self._nbrs.get(node_id, ())) >= 3

    def segment_km(self, a: RoadNode, b: RoadNode) -> float:
        key = (a.id, b.id)
        if key not in self._km:
            self._km[key] = _node_km(a, b)
        return self._km[key]


def load_roads(path: str | Path) -> RoadNetwork:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    ways = [
        Way(id=w["id"], name=w.get("name", ""), ref=w.get("ref", ""), highway=w["hw"],
            nodes=tuple(RoadNode(*n) for n in w["n"]), bridge=bool(w.get("br", 0)))
        for w in raw
    ]
    return RoadNetwork(ways)


def _flooded(n: RoadNode, wave_height_m: float, cfg: ModelConfig) -> bool:
    level = flood_level_at(wave_height_m, n.dist, cfg)
    return level > 0 and n.elev < level


def _node_km(a: RoadNode, b: RoadNode) -> float:
    return distance_km(a.lat, a.lon, b.lat, b.lon)


def _line(nodes, props) -> dict:
    return {"type": "Feature", "properties": props,
            "geometry": {"type": "LineString", "coordinates": [[n.lon, n.lat] for n in nodes]}}


def _nearest_junction(net: RoadNetwork, dry: dict, start: int) -> int:
    """Closest junction by road, walking only on dry segments (Dijkstra, max MAX_JUNCTION_KM).

    Works across ways: OSM splits one road into many short ways.
    Falls back to the start node when there is no junction in range.
    """
    queue, done = [(0.0, start)], set()
    while queue:
        km, node = heapq.heappop(queue)
        if node in done:
            continue
        done.add(node)
        if net.is_junction(node):
            return node
        for nxt, seg_km in dry.get(node, ()):
            if nxt not in done and km + seg_km <= MAX_JUNCTION_KM:
                heapq.heappush(queue, (km + seg_km, nxt))
    return start


def _connected_inland(dry: dict, nodes: dict[int, RoadNode], inland_km: float) -> set[int]:
    """All nodes that can reach the inland network without touching a flooded segment."""
    seen = {i for i in dry if nodes[i].dist >= inland_km}
    stack = list(seen)
    while stack:
        for nxt, _ in dry[stack.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _merge_blocks(blocks: dict, radius_km: float) -> list[dict]:
    """Merge nearby block points of the same road (e.g. both carriageways of a highway).

    Different roads are never merged: one patrol cannot close two roads.
    """
    merged: list[dict] = []
    for b in sorted(blocks.values(), key=lambda b: (b["rank"], sorted(b["roads"])[0])):
        named = b["roads"] - {UNNAMED}
        for m in merged:
            same_road = named <= m["roads"] if named else True   # unnamed = ramp of the nearby road
            if same_road and distance_km(m["lat"], m["lon"], b["lat"], b["lon"]) <= radius_km:
                m["count"] += 1
                break
        else:
            merged.append({**b, "roads": set(b["roads"]), "count": 1})
    return merged


def _nearest_place(lat: float, lon: float, places) -> dict | None:
    best, best_d = None, float("inf")
    for p in places or ():
        if abs(p.lat - lat) > 0.3:   # > 30 km away, skip the expensive part
            continue
        d = distance_km(lat, lon, p.lat, p.lon)
        if d < best_d:
            best, best_d = p, d
    return None if best is None else {"name": best.name, "km": round(best_d, 1)}


def analyze_roads(net: RoadNetwork, wave_height_m: float, cfg: ModelConfig = ModelConfig(),
                  max_block_points: int = 500, corridor_max_km: float = 12.0, places=None) -> dict:
    validate_wave_height(wave_height_m)
    # 1. which segments are under water (a segment is closed if either end is)
    nodes: dict[int, RoadNode] = {}
    dry: dict[int, list[tuple[int, float]]] = {}
    status: list[list[bool]] = []
    touches_flood: dict[int, list[Way]] = {}
    reach_km = wave_height_m * cfg.runup_factor / cfg.decay_m_per_km
    for way in net.ways:
        ns = way.nodes
        # elevation under a bridge is the valley floor, not the deck
        wet = [not way.bridge and n.dist < reach_km and _flooded(n, wave_height_m, cfg) for n in ns]
        seg = [a or b for a, b in zip(wet, wet[1:])]
        status.append(seg)
        for n in ns:
            nodes[n.id] = n
        for i, closed in enumerate(seg):
            a, b = ns[i], ns[i + 1]
            if closed:
                for n in (a, b):
                    touches_flood.setdefault(n.id, []).append(way)
            else:
                km = net.segment_km(a, b)
                dry.setdefault(a.id, []).append((b.id, km))
                dry.setdefault(b.id, []).append((a.id, km))

    # 2. dry network that still leads inland
    inland = _connected_inland(dry, nodes, max(INLAND_KM, reach_km))

    # 3. map lines: split every way into runs of equal status
    flooded_f: list[dict] = []
    corridor_f: list[dict] = []
    cut_off_f: list[dict] = []
    closed_km = 0.0
    for way, seg in zip(net.ways, status):
        start = 0
        for i in range(1, len(seg) + 1):
            if i < len(seg) and seg[i] == seg[start]:
                continue
            run = way.nodes[start:i + 1]   # boundary node is shared so lines touch
            props = {"name": way.label, "highway": way.highway}
            if seg[start]:
                flooded_f.append(_line(run, {**props, "kind": "flooded"}))
                closed_km += sum(net.segment_km(a, b) for a, b in zip(run, run[1:]))
            elif hw_rank(way.highway) <= 1 and min(n.dist for n in run) <= corridor_max_km:
                if run[0].id in inland:
                    corridor_f.append(_line(run, {**props, "kind": "corridor"}))
                else:
                    cut_off_f.append(_line(run, {**props, "kind": "cut_off"}))
            start = i

    # 4. block points: where a driver coming from inland would enter the water
    blocks: dict[int, dict] = {}
    for node_id in touches_flood.keys() & inland:
        node = nodes[_nearest_junction(net, dry, node_id)]
        b = blocks.setdefault(node.id, {"lat": node.lat, "lon": node.lon, "roads": set(), "rank": 3})
        for way in touches_flood[node_id]:
            b["roads"].add(way.label)
            b["rank"] = min(b["rank"], hw_rank(way.highway))
    merged = _merge_blocks(blocks, MERGE_RADIUS_KM)
    # most important roads first, then north to south so the list reads geographically
    ordered = sorted(merged, key=lambda b: (b["rank"], -b["lat"]))[:max_block_points]
    block_f = [{
        "type": "Feature",
        "properties": {"roads": sorted(b["roads"] - {UNNAMED}) or [UNNAMED], "priority": _PRIORITY[b["rank"]],
                       "rank": b["rank"], "near": _nearest_place(b["lat"], b["lon"], places),
                       "merged": b["count"]},
        "geometry": {"type": "Point", "coordinates": [b["lon"], b["lat"]]},
    } for b in ordered]

    def fc(features):
        return {"type": "FeatureCollection", "features": features}

    return {
        "wave_height_m": wave_height_m,
        "flooded_roads": fc(flooded_f),
        "open_corridors": fc(corridor_f),
        "cut_off_roads": fc(cut_off_f),
        "block_points": fc(block_f),
        "summary": {"closed_road_km": round(closed_km, 1), "block_points": len(block_f),
                    "block_points_total": len(merged)},
    }
