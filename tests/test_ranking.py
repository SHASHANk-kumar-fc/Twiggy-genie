import pytest

from app.agent.genie import dish_options
from app.services.ranking import price_fit, quality, score, time_fit
from app.services.taste_service import Taste


def test_a_well_rated_dish_beats_a_faster_poor_one():
    """Two real dishes: Peanut Chikki in Pune, with a usual budget of ₹300."""
    fast_but_poor = score(3.3, 4.6, 126, 27, budget=300)
    slow_but_good = score(4.8, 3.9, 156, 50, budget=300)
    assert fast_but_poor == pytest.approx(0.563, abs=0.001)
    assert slow_but_good == pytest.approx(0.747, abs=0.001)


def test_each_part_behaves():
    assert quality(3) == 0 and quality(4) == 0.5 and quality(2) == 0
    # Cheaper is not better inside the budget. 15% above it halves the score.
    assert price_fit(100, 300) == price_fit(300, 300) == 1
    assert price_fit(345, 300) == pytest.approx(0.5)
    assert time_fit(20) > 0.9 and time_fit(45) == 0.5 and time_fit(65) < 0.1


def test_parts_that_do_not_apply_are_left_out():
    # No budget: the price changes nothing.
    assert score(4, 4, 100, 30) == score(4, 4, 700, 30)
    # A perfect dish stays perfect whichever parts are used.
    assert score(5, 5, 100, 0) == pytest.approx(score(5, 5, 100, 0, budget=300), abs=0.01)


def test_taste_grows_with_orders_and_stays_below_quality():
    first, regular = Taste(orders=1), Taste(orders=20)
    assert first.confidence < 0.2 and regular.confidence == 0.8
    # Even a regular favourite does not lift a 3.2 above a 4.6.
    assert score(3.2, 4, 200, 30, taste_match=1, taste_confidence=0.8) < score(4.6, 4, 200, 30)


def test_options_are_varied_and_expensive_ones_come_last():
    def dish(n, name, over=False):
        return {
            "dish_id": f"D{n}", "name": name, "price": 100, "spice_level": 1, "eta_minutes": 20,
            "rating": 4, "your_taste": "", "over_usual_budget": over, "allowed": True, "rank": n,
        }

    found = [
        {"name": "A", "rating": 4, "dishes": [
            dish(1, "Idli (Large)"), dish(2, "Idli (Regular)"), dish(3, "Upma")]},
        {"name": "B", "rating": 4, "dishes": [dish(4, "Dosa", over=True), dish(5, "Vada")]},
        {"name": "C", "rating": 4, "dishes": [dish(6, "Idli")]},
    ]
    ids = [o["dish_id"] for o in dish_options(found, None, None)]
    assert ids == ["D1", "D5", "D2", "D6", "D3", "D4"]
