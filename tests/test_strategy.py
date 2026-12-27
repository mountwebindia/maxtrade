import pytest

from maxtrade.strategy import (
    classify_day_trend, evaluate_entry, liquidation_distance,
    position_size, scalp_levels,
)


def test_size_is_one_twentieth_of_capital():
    assert position_size(100_000) == 5_000


def test_liquidation_distance_about_50_points_at_30x():
    assert liquidation_distance(1580) == pytest.approx(52.67, abs=0.1)


def test_scalp_levels_long_and_short():
    long_levels = scalp_levels(1580, "LONG")
    assert long_levels["book_safe"] == 1584.5
    assert long_levels["hard_stop"] == 1570
    short_levels = scalp_levels(1580, "SHORT")
    assert short_levels["book_safe"] == 1575.5
    assert short_levels["hard_stop"] == 1590


def test_range_day_both_sides_at_levels():
    long_decision = evaluate_entry("LONG", "RANGE", 1576, 1574, 1585,
                                   confirmation=True)
    assert long_decision.allowed
    short_decision = evaluate_entry("SHORT", "RANGE", 1584, 1574, 1585,
                                    confirmation=True)
    assert short_decision.allowed


def test_no_counter_trend_and_no_range_middle():
    assert not evaluate_entry("SHORT", "BULLISH", 1584, 1574, 1585,
                              confirmation=True).allowed
    assert not evaluate_entry("LONG", "RANGE", 1580, 1574, 1585,
                              confirmation=True).allowed


def test_confirmation_news_and_daily_limit_block():
    assert not evaluate_entry("LONG", "RANGE", 1576, 1574, 1585).allowed
    assert not evaluate_entry("LONG", "RANGE", 1576, 1574, 1585,
                              confirmation=True, news_risk=True).allowed
    assert not evaluate_entry("LONG", "RANGE", 1576, 1574, 1585,
                              confirmation=True, trades_today=3).allowed


def test_pullback_invalidation_blocks():
    decision = evaluate_entry("LONG", "BULLISH", 1576, 1574, 1585,
                              confirmation=True, pullback_invalidation=1578)
    assert not decision.allowed


def test_classify_day_trend():
    rising = [1500 + i for i in range(60)]
    assert classify_day_trend(rising, [c + 1 for c in rising],
                              [c - 1 for c in rising]) == "BULLISH"
    flat = [1580 + (i % 3) for i in range(60)]
    assert classify_day_trend(flat, [c + 2 for c in flat],
                              [c - 2 for c in flat]) == "RANGE"
