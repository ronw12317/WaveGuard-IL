import pytest

from app.model.geo import (Coastline, decode_terrarium, dist_to_polyline_km, distance_km,
                           latlon_to_tile, point_in_ring)

LINE = [(32.0, 34.7), (33.0, 34.7)]  # straight N-S coast at lon 34.7


def test_decode_sea_level():
    assert decode_terrarium(128, 0, 0) == 0.0


def test_decode_positive_and_negative():
    assert decode_terrarium(128, 100, 0) == 100.0
    assert decode_terrarium(127, 255, 0) == -1.0


def test_point_on_line_is_zero():
    assert dist_to_polyline_km(32.5, 34.7, LINE) == pytest.approx(0, abs=1e-6)


def test_point_east_of_coast_about_right():
    # 0.1 deg lon at lat ~32.5 is ~9.4 km
    assert dist_to_polyline_km(32.5, 34.8, LINE) == pytest.approx(9.4, abs=0.3)


def test_beyond_segment_end_uses_endpoint():
    assert dist_to_polyline_km(34.0, 34.7, LINE) == pytest.approx(111.2, abs=1)


def test_short_polyline_rejected():
    with pytest.raises(ValueError):
        dist_to_polyline_km(32, 34, [(32, 34)])


def test_tile_known_point():
    x, y, px, py = latlon_to_tile(0.0, 0.0, 1)
    assert (x, y) == (1, 1) and px == pytest.approx(0) and py == pytest.approx(0)


def test_coastline_index_equals_brute_force():
    line = [(32.0, 34.7), (32.3, 34.8), (32.31, 34.6), (33.0, 34.9)]
    coast = Coastline([line])
    for p in [(32.3, 34.79), (31.0, 34.0), (33.5, 35.5), (32.6, 35.6)]:
        assert coast.distance_km(*p) == pytest.approx(dist_to_polyline_km(*p, line))


def test_point_in_ring():
    square = [(0, 0), (0, 1), (1, 1), (1, 0)]
    assert point_in_ring(0.5, 0.5, square) and not point_in_ring(1.5, 0.5, square)


def test_distance_haifa_tel_aviv():
    assert distance_km(32.82, 34.99, 32.08, 34.78) == pytest.approx(84.6, abs=1)
