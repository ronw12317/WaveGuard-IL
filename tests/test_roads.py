import json

import pytest

from app.model.risk import Settlement
from app.model.roads import RoadNetwork, RoadNode, Way, analyze_roads, hw_rank, load_roads


def N(i, lat, lon, elev, dist):
    return RoadNode(i, lat, lon, elev, dist)


def inland_road(node_id, lat=32.0):
    """Connects a node to the inland network (> 10 km from the coast)."""
    return Way(50 + node_id, "Inland", "", "secondary", (
        N(node_id, lat, 34.78, 40, 3.0), N(500 + node_id, lat, 34.90, 60, 14.0)))


def coastal_road(highway="primary"):
    # runs from the coast inland: low+close -> high+far
    return Way(1, "Coast Rd", "4", highway, (
        N(1, 32.00, 34.75, 2, 0.2), N(2, 32.00, 34.76, 4, 1.0),
        N(3, 32.00, 34.77, 20, 2.0), N(4, 32.00, 34.78, 40, 3.0)))


def crossing_road():
    return Way(2, "Cross St", "", "secondary", (N(3, 32.00, 34.77, 20, 2.0), N(5, 32.01, 34.77, 25, 2.0)))


def test_hw_rank():
    assert hw_rank("motorway_link") == 0 and hw_rank("primary") == 1
    assert hw_rank("secondary") == 2 and hw_rank("residential") == 3


def test_block_point_is_junction_on_safe_side():
    r = analyze_roads(RoadNetwork([coastal_road(), crossing_road(), inland_road(4)]), 5)
    pts = r["block_points"]["features"]
    assert len(pts) == 1
    assert pts[0]["geometry"]["coordinates"] == [34.77, 32.00]  # node 3 = the junction
    assert "כביש 4" in pts[0]["properties"]["roads"]
    assert pts[0]["properties"]["priority"] == "high"
    assert r["summary"]["closed_road_km"] > 0


def test_block_falls_back_to_transition_node_without_junction():
    r = analyze_roads(RoadNetwork([coastal_road(), inland_road(4)]), 5)
    assert r["block_points"]["features"][0]["geometry"]["coordinates"] == [34.77, 32.00]


def test_flooded_and_corridor_geometry():
    r = analyze_roads(RoadNetwork([coastal_road("motorway"), inland_road(4)]), 5)
    assert len(r["flooded_roads"]["features"]) == 1
    assert len(r["open_corridors"]["features"]) == 1  # safe motorway part within 12 km


def test_secondary_is_not_an_evacuation_corridor():
    r = analyze_roads(RoadNetwork([coastal_road("secondary")]), 5)
    assert r["open_corridors"]["features"] == []


def test_no_wave_no_closures():
    r = analyze_roads(RoadNetwork([coastal_road()]), 0)
    assert r["flooded_roads"]["features"] == [] and r["block_points"]["features"] == []
    assert r["summary"]["closed_road_km"] == 0


def test_fully_flooded_road_has_no_entry_block_point():
    r = analyze_roads(RoadNetwork([coastal_road()]), 30)
    assert len(r["flooded_roads"]["features"]) == 1
    assert r["block_points"]["features"] == []


def test_short_way_ignored():
    w = Way(9, "x", "", "primary", (N(1, 32, 34.7, 1, 0.1),))
    assert analyze_roads(RoadNetwork([w]), 10)["flooded_roads"]["features"] == []


@pytest.mark.parametrize("bad", [-1, 31, None])
def test_invalid_wave_rejected(bad):
    with pytest.raises(ValueError):
        analyze_roads(RoadNetwork([coastal_road()]), bad)


def test_load_roads_roundtrip(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps([{"id": 1, "name": "A", "ref": "", "hw": "primary",
                              "n": [[1, 32.0, 34.7, 3.0, 0.5], [2, 32.0, 34.71, 9.0, 1.5]]}]))
    net = load_roads(p)
    assert net.ways[0].label == "A" and len(net.ways[0].nodes) == 2


def test_label_prefers_route_number():
    assert Way(1, "2 North", "2", "motorway", ()).label == "כביש 2"
    assert Way(1, "x", "2;4", "motorway", ()).label == "כביש 2/4"
    assert Way(1, "Cross St", "", "secondary", ()).label == "Cross St"
    assert Way(1, "", "", "secondary", ()).label == "כביש ללא שם"


def test_bridge_is_never_flooded():
    bridge = Way(1, "", "2", "motorway", tuple(
        N(i, 32.0, 34.75 + i * 0.001, 1, 0.3) for i in range(1, 5)), bridge=True)
    r = analyze_roads(RoadNetwork([bridge]), 10)
    assert r["flooded_roads"]["features"] == [] and r["block_points"]["features"] == []


def test_way_split_in_two_is_not_a_junction():
    a = Way(1, "", "2", "primary", (N(1, 32.0, 34.75, 2, 0.2), N(2, 32.0, 34.76, 4, 1.0), N(3, 32.0, 34.77, 20, 2.0)))
    b = Way(2, "", "2", "primary", (N(3, 32.0, 34.77, 20, 2.0), N(4, 32.0, 34.78, 40, 3.0)))
    net = RoadNetwork([a, b])
    assert not net.is_junction(3)  # only continues the same road
    assert RoadNetwork([a, b, crossing_road()]).is_junction(3)


def test_junction_found_further_along_the_road():
    nodes = [N(1, 32.0, 34.75, 2, 0.2), N(2, 32.0, 34.76, 4, 1.0)]
    nodes += [N(10 + i, 32.0, 34.77 + i * 0.002, 30 + i, 2.0 + i * 0.2) for i in range(6)]
    way = Way(1, "", "4", "primary", tuple(nodes))
    side = Way(2, "", "", "secondary", (nodes[5], N(99, 32.01, 34.78, 40, 3.0)))
    side2 = Way(3, "", "", "secondary", (nodes[5], N(98, 31.99, 34.78, 40, 3.0)))
    r = analyze_roads(RoadNetwork([way, side, side2, inland_road(15)]), 5)
    # flood ends at node 2; first real junction is nodes[5], not the transition node itself
    assert r["block_points"]["features"][0]["geometry"]["coordinates"] == [nodes[5].lon, nodes[5].lat]


def test_nearby_block_points_merge_and_report_nearest_place():
    north = Way(1, "", "2", "motorway", (N(1, 32.0000, 34.75, 2, 0.2), N(2, 32.0000, 34.76, 4, 1.0), N(3, 32.0000, 34.77, 20, 2.0)))
    south = Way(2, "", "2", "motorway", (N(4, 32.0010, 34.75, 2, 0.2), N(5, 32.0010, 34.76, 4, 1.0), N(6, 32.0010, 34.77, 20, 2.0)))
    places = [Settlement("Netanya", 32.002, 34.771, 30, 1.0), Settlement("Far", 33.0, 35.0, 10, 1.0)]
    r = analyze_roads(RoadNetwork([north, south, inland_road(3), inland_road(6)]), 5, places=places)
    pts = r["block_points"]["features"]
    assert len(pts) == 1 and pts[0]["properties"]["merged"] == 2
    assert pts[0]["properties"]["near"]["name"] == "Netanya"
    assert r["summary"]["block_points_total"] == 1


def test_dry_road_surrounded_by_water_is_cut_off_not_a_corridor():
    # dry hill (nodes 2-3) with flooded road on both sides, nothing leads inland
    hill = Way(1, "", "2", "primary", (N(1, 32, 34.75, 2, 0.2), N(2, 32, 34.76, 30, 0.5),
                                       N(3, 32, 34.77, 30, 0.8), N(4, 32, 34.78, 1, 1.0)))
    r = analyze_roads(RoadNetwork([hill]), 5)
    assert r["open_corridors"]["features"] == []
    assert len(r["cut_off_roads"]["features"]) == 1
    assert r["block_points"]["features"] == []   # police cannot get there either


def test_different_roads_are_not_merged():
    a = Way(1, "", "2", "motorway", (N(1, 32.000, 34.75, 2, 0.2), N(3, 32.000, 34.77, 20, 2.0)))
    b = Way(2, "", "4", "primary", (N(4, 32.001, 34.75, 2, 0.2), N(6, 32.001, 34.77, 20, 2.0)))
    r = analyze_roads(RoadNetwork([a, b, inland_road(3), inland_road(6)]), 5)
    assert len(r["block_points"]["features"]) == 2


def test_junction_search_crosses_from_one_way_to_the_next():
    a = Way(1, "", "4", "primary", (N(1, 32, 34.75, 2, 0.2), N(2, 32, 34.77, 30, 2.0)))
    b = Way(2, "", "4", "primary", (N(2, 32, 34.77, 30, 2.0), N(3, 32, 34.775, 30, 2.5)))
    r = analyze_roads(RoadNetwork([a, b, inland_road(3), Way(3, "S", "", "secondary", (
        N(3, 32, 34.775, 30, 2.5), N(9, 32.01, 34.775, 30, 2.5)))]), 5)
    assert r["block_points"]["features"][0]["geometry"]["coordinates"] == [34.775, 32]
