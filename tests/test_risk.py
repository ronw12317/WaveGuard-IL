import pytest

from app.model.risk import (ModelConfig, RiskLevel, Settlement, assess,
                            assess_all, flood_level_at, validate_wave_height)

CFG = ModelConfig()


def s(elev, dist):
    return Settlement("x", 32.0, 34.8, elev, dist)


def test_low_and_close_evacuates():
    assert assess(s(5, 0.2), 5, CFG).level == RiskLevel.EVACUATE_NOW


def test_high_ground_safe():
    assert assess(s(750, 55), 10, CFG).level == RiskLevel.SAFE


def test_zero_wave_everything_safe():
    assert assess(s(0, 0), 0, CFG).level == RiskLevel.SAFE


def test_threshold_boundary_goes_to_standby():
    # flood level at 1km for 5m wave = 10 - 3 = 7 ; elevation == 7 is NOT flooded
    assert assess(s(7, 1), 5, CFG).level == RiskLevel.STANDBY


def test_standby_upper_boundary_is_safe():
    assert assess(s(12, 1), 5, CFG).level == RiskLevel.SAFE


def test_far_inland_flood_level_floors_at_zero():
    assert flood_level_at(2, 100, CFG) == 0.0


def test_below_sea_level_inland_not_at_risk_when_far():
    assert assess(s(-400, 40), 5, CFG).level == RiskLevel.SAFE


@pytest.mark.parametrize("bad", [-1, 31, float("nan"), None])
def test_invalid_wave_height_rejected(bad):
    with pytest.raises(ValueError):
        validate_wave_height(bad)


def test_assess_all_rejects_invalid():
    with pytest.raises(ValueError):
        assess_all([s(1, 1)], -3)


def city(population, *samples):
    return Settlement("c", 32.0, 34.8, 50, 3, population, samples)


def test_partly_flooded_city():
    a = assess(city(1000, (2, 0.1), (50, 3), (50, 3), (50, 3)), 5, CFG)
    assert a.level == RiskLevel.PARTIAL and a.flooded_share == 0.25 and a.evacuees == 250


def test_half_flooded_city_is_full_evacuation():
    assert assess(city(1000, (2, 0.1), (50, 3)), 5, CFG).level == RiskLevel.EVACUATE_NOW


def test_unknown_population_is_not_zero():
    assert assess(city(None, (2, 0.1)), 5, CFG).evacuees is None
    assert assess(city(None, (90, 3)), 5, CFG).evacuees == 0   # dry: nobody to evacuate


def test_red_sea_is_not_reported_as_safe():
    eilat = Settlement("Eilat", 29.557, 34.95, 2, 200)
    assert assess(eilat, 30, CFG).level == RiskLevel.NOT_COVERED
