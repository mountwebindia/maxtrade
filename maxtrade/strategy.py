"""Owner strategy rules for MaxTrade (paper mode).

Rules noted with the owner on 2026-12-27:
- First read the day trend: bullish, bearish, or range. Trade only when
  direction is clear; never trade against the market.
- Trend day: scalp only in the trend direction (pullback entries allowed,
  but watch how deep the pullback can go and where the trend flips).
- Range day: both sides at the levels - long bounce at support,
  short rejection at resistance. Never enter in the middle of the range.
- Scalp booking: once price moves 4-5 points in favour, book/safe the
  position; never let a +4-5 scalp turn into a loss.
- Size: play with size, never whole capital - 1/20th of capital per trade.
- A 50-point spike is possible depending on market condition, and big
  news can bring sudden movement: keep a hard stop-loss (8-10 points max,
  with buffer beyond the level/wick) and pause entries around major news.
  At ~30x leverage liquidation is roughly 50 points away; liquidation is
  not a stop-loss.
- Confirmation first: never enter on a mere level touch or on the first
  breakout close alone (fake breakout lesson, 2026-12-27).
- Max 2-3 trades a day, no revenge trades after a stop-loss hit.

Pure functions only - no orders, no exchange access. Paper/signal use.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any


@dataclass(frozen=True)
class StrategyRules:
    capital_fraction: float = 1 / 20      # 1/20th of capital per trade
    scalp_book_points: float = 4.5        # book/safe at +4-5 points
    hard_stop_min_points: float = 8.0
    hard_stop_max_points: float = 10.0
    leverage: float = 30.0
    max_trades_per_day: int = 3
    news_pause: bool = True               # no entry around major news
    require_confirmation: bool = True     # bounce/rejection candle first


RULES = StrategyRules()


def _ema(values: list[float], period: int) -> float:
    multiplier = 2 / (period + 1)
    value = sum(values[:period]) / period
    for price in values[period:]:
        value = (price - value) * multiplier + value
    return value


def classify_day_trend(closes: list[float], highs: list[float],
                       lows: list[float]) -> str:
    """Return 'BULLISH', 'BEARISH' or 'RANGE' for the day."""
    if len(closes) < 50 or not (len(closes) == len(highs) == len(lows)):
        raise ValueError("At least 50 aligned candles are required")
    if not all(isfinite(v) and v > 0 for v in closes + highs + lows):
        raise ValueError("Prices must be positive and finite")
    price = closes[-1]
    fast, slow = _ema(closes, 20), _ema(closes, 50)
    day_range = max(highs) - min(lows)
    # Flat EMAs inside a contained range = range day, both sides allowed.
    if day_range > 0 and abs(fast - slow) < 0.15 * day_range:
        return "RANGE"
    if price > fast > slow:
        return "BULLISH"
    if price < fast < slow:
        return "BEARISH"
    return "RANGE"


def position_size(capital: float, rules: StrategyRules = RULES) -> float:
    """Capital to put on one trade: 1/20th, never the whole capital."""
    if not isfinite(capital) or capital <= 0:
        raise ValueError("Capital must be positive and finite")
    return capital * rules.capital_fraction


def liquidation_distance(price: float, rules: StrategyRules = RULES) -> float:
    """Rough points to liquidation at the owner's leverage (~50 at 30x).

    Information only - liquidation is not a stop-loss.
    """
    if not isfinite(price) or price <= 0:
        raise ValueError("Price must be positive and finite")
    return price / rules.leverage


def scalp_levels(entry: float, direction: str,
                 rules: StrategyRules = RULES) -> dict[str, float]:
    """Book/safe level and hard stop for a scalp entry."""
    if direction not in {"LONG", "SHORT"}:
        raise ValueError("Direction must be LONG or SHORT")
    if not isfinite(entry) or entry <= 0:
        raise ValueError("Entry must be positive and finite")
    sign = 1 if direction == "LONG" else -1
    return {
        "entry": entry,
        "book_safe": entry + sign * rules.scalp_book_points,
        "hard_stop": entry - sign * rules.hard_stop_max_points,
        "liquidation_approx": entry - sign * liquidation_distance(entry, rules),
    }


@dataclass
class EntryDecision:
    allowed: bool
    direction: str
    day_trend: str
    blockers: list[str] = field(default_factory=list)
    levels: dict[str, float] | None = None
    size_fraction: float = RULES.capital_fraction


def evaluate_entry(direction: str, day_trend: str, price: float,
                   support: float, resistance: float,
                   confirmation: bool = False,
                   news_risk: bool = False,
                   trades_today: int = 0,
                   pullback_invalidation: float | None = None,
                   rules: StrategyRules = RULES) -> EntryDecision:
    """Apply the owner strategy to a proposed entry. Paper/signal only."""
    if direction not in {"LONG", "SHORT"}:
        raise ValueError("Direction must be LONG or SHORT")
    if day_trend not in {"BULLISH", "BEARISH", "RANGE"}:
        raise ValueError("Day trend must be BULLISH, BEARISH or RANGE")
    if not all(isfinite(v) and v > 0 for v in (price, support, resistance)):
        raise ValueError("Prices must be positive and finite")
    if not support < resistance:
        raise ValueError("Support must be below resistance")

    blockers: list[str] = []

    # Direction clarity: never against the market.
    if day_trend == "BULLISH" and direction == "SHORT":
        blockers.append("Counter-trend short on a bullish day")
    if day_trend == "BEARISH" and direction == "LONG":
        blockers.append("Counter-trend long on a bearish day")

    # Entries only near a level, never in the middle of the range.
    width = resistance - support
    if direction == "LONG" and price > support + 0.35 * width:
        blockers.append("Long too far from support (range middle/top)")
    if direction == "SHORT" and price < resistance - 0.35 * width:
        blockers.append("Short too far from resistance (range middle/bottom)")

    # Confirmation first: no mere touch, no first breakout close alone.
    if rules.require_confirmation and not confirmation:
        blockers.append("No bounce/rejection confirmation candle yet")

    # Big news = sudden movement risk.
    if rules.news_pause and news_risk:
        blockers.append("Major news risk - sudden movement possible, pause")

    # Pullback depth: if price already crossed the flip level, no entry.
    if pullback_invalidation is not None:
        if direction == "LONG" and price < pullback_invalidation:
            blockers.append("Pullback broke invalidation - trend may flip bearish")
        if direction == "SHORT" and price > pullback_invalidation:
            blockers.append("Pullback broke invalidation - trend may flip bullish")

    if trades_today >= rules.max_trades_per_day:
        blockers.append("Daily trade limit reached - no revenge trade")

    levels = None if blockers else scalp_levels(price, direction, rules)
    return EntryDecision(allowed=not blockers, direction=direction,
                         day_trend=day_trend, blockers=blockers,
                         levels=levels, size_fraction=rules.capital_fraction)
