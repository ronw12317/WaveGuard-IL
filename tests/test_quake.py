import math

import pytest

from app.model.quake import (Quake, SeaGrid, Threat, analyze_quake, keep_main_sea, threat_level,
                             wave_height_range)

N, I, A, W = Threat.NONE, Threat.INFORMATION, Threat.ADVISORY, Threat.WATCH


@pytest.mark.parametrize("mag, depth, inland, dist, expected", [
    # official NEAMTWS table, offshore, depth < 100 km: local / regional / basin
    (5.5, 10, 0, 50, N),
    (6.0, 10, 0, 50, A), (6.0, 10, 0, 300, I), (6.0, 10, 0, 900, I),
    (6.5, 10, 0, 50, W), (6.5, 10, 0, 300, A), (6.5, 10, 0, 900, I),
    (7.0, 10, 0, 50, W), (7.0, 10, 0, 300, W), (7.0, 10, 0, 900, A),
    (7.1, 10, 0, 900, W),
    (6.5, 10, 41, 50, N), (6.6, 10, 41, 50, W),   # 40-100 km inland: only above 6.5
    (8.0, 10, 101, 50, N),                        # too far inland
    (8.0, 100, 0, 50, I),                         # deep
])
def test_official_matrix(mag, depth, inland, dist, expected):
    assert threat_level(mag, depth, inland, dist) == expected


def flat_sea(depth=1000, rows=40, cols=80):
    return SeaGrid(31.0, 30.0, 0.05, [[depth] * cols for _ in range(rows)])


def test_wave_speed_over_flat_sea():
    g = flat_sea()
    minutes = g.travel_minutes(20, 0)[20][60]
    km = 60 * 0.05 * 111.195 * math.cos(math.radians(32.0))
    assert minutes == pytest.approx(km * 1000 / math.sqrt(9.81 * 1000) / 60, rel=0.01)


def test_wave_does_not_cross_land():
    g = flat_sea()
    for row in g.depth:
        row[30] = 0
    assert g.travel_minutes(20, 0)[20][60] == math.inf


def test_wave_height_grows_with_magnitude_and_drops_with_distance():
    assert wave_height_range(8, 300)[1] > wave_height_range(7, 300)[1]
    assert wave_height_range(8, 300)[1] > wave_height_range(8, 900)[1]
    assert wave_height_range(7, 1)[1] == pytest.approx(2 * 10 ** 0.2)   # cap close to the source


def test_no_threat_gives_no_wave():
    r = analyze_quake(Quake(32, 31, 5.0, 10), flat_sea(), [(32, 33)])
    assert r["threat"] == "none" and r["wave_high_m"] == 0 and r["arrival_min"] is None


def test_outside_the_model_area():
    with pytest.raises(ValueError):
        analyze_quake(Quake(50, 31, 8, 10), flat_sea(), [(32, 33)])


def test_only_the_main_sea_is_kept():
    # the left sea touches itself diagonally; the lake on the right is separate
    assert keep_main_sea([[9, 0, 0, 0], [0, 9, 0, 5], [0, 9, 0, 5]]) == [[9, 0, 0, 0], [0, 9, 0, 0], [0, 9, 0, 0]]
