from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from maxtrade.adaptive_forecast import (
    ForecastLedger, HORIZON, HOUR, MIN_TRAIN, PAIRS, snapshot, utc_ms,
)


T0 = datetime(2026, 10, 1, 12, 15, tzinfo=timezone.utc)


def report(now, *, future_sentiment=False, pair=PAIRS[0], rsi=55):
    now_iso = now.isoformat()
    expiry = (now + timedelta(minutes=30)).isoformat()
    evidence = [{'interval': interval, 'product': 'Spot', 'symbol': pair, 'completed': True,
                 'retrieved_at': now_iso, 'event_time': now_iso, 'expires_at': expiry,
                 'values': {'rsi': rsi, 'ema20': 105, 'ema50': 100}}
                for interval in ('1h', '4h')]
    future = (now + timedelta(minutes=5)).isoformat()
    return {'product': 'Spot', 'symbol': pair, 'created_at': now_iso, 'evidence': evidence,
            'sentiment': {'value': 65, 'retrieved_at': future if future_sentiment else now_iso,
                          'event_time': now_iso, 'expires_at': expiry},
            'news': {'retrieved_at': now_iso, 'expires_at': expiry, 'items': [
                {'event_time': (now - timedelta(hours=1)).isoformat(), 'title': 'Bitcoin markets'},
                {'event_time': future, 'title': 'Future BTC publication'}]},
            'derivatives': {'retrieved_at': now_iso, 'event_time': now_iso, 'expires_at': expiry,
                            'instrument': 'BTC-PERPETUAL',
                            'values': {'funding_8h': 0.001, 'spread_percent': 0.02}}}


def bars(forecast, up):
    return [{'time': ts, 'open': 100, 'close': 101 if up else 99}
            for ts in range(forecast['start_ms'], forecast['end_ms'], HOUR)]


class AdaptiveForecastTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ledger = ForecastLedger(Path(temp.name) / 'test.sqlite')

    def test_unavailable_and_future_sources_are_not_counted(self):
        evidence, coverage = snapshot(report(T0, future_sentiment=True), T0)
        self.assertFalse(coverage['sentiment'])
        self.assertEqual(evidence[4], 0.5)
        self.assertEqual(evidence[5:7], [1, 1])
        with_missing = report(T0)
        with_missing['evidence'].pop()
        self.assertIsNone(snapshot(with_missing, T0))

    def test_requires_complete_nonoverlapping_windows(self):
        first = self.ledger.issue(report(T0), T0)
        self.assertEqual(first['end_ms'] - first['start_ms'], HORIZON)
        self.assertGreater(first['start_ms'], utc_ms(T0))
        self.assertIsNone(first['probability_up'])
        next_hour = T0 + timedelta(hours=1)
        duplicate = self.ledger.issue(report(next_hour), next_hour)
        self.assertFalse(duplicate['created'])
        self.assertEqual(duplicate['issued_ms'], first['issued_ms'])
        mature = T0 + timedelta(hours=5)
        complete = bars(first, True)
        self.assertEqual(self.ledger.score(PAIRS[0], complete, T0), 0)
        self.assertEqual(self.ledger.score(PAIRS[0], complete[:-1], mature), 0)
        self.assertEqual(self.ledger.score(PAIRS[0], complete + complete[:1], mature), 0)
        self.assertEqual(self.ledger.score(PAIRS[0], complete, mature), 1)
        self.assertEqual(self.ledger.score(PAIRS[0], bars(first, False), mature), 0)
        self.assertEqual(self.ledger.metrics(PAIRS[0], next_hour)['pending'], 1)

    def test_learns_only_from_previously_resolved_windows(self):
        for i in range(MIN_TRAIN):
            now = T0 + timedelta(hours=i * 5)
            up = i % 2 == 0
            sample = self.ledger.issue(report(now, rsi=70 if up else 30), now)
            self.assertIsNone(sample['probability_up'])
            self.assertEqual(self.ledger.score(PAIRS[0], bars(sample, up), now + timedelta(hours=5)), 1)
        next_time = T0 + timedelta(hours=MIN_TRAIN * 5)
        issued = self.ledger.issue(report(next_time, rsi=70), next_time)
        self.assertEqual(issued['training_samples'], MIN_TRAIN)
        self.assertGreater(issued['probability_up'], 0.5)
        self.assertEqual(self.ledger.metrics(PAIRS[0], next_time)['evaluated'], 0)
        scored_at = next_time + timedelta(hours=5)
        self.ledger.score(PAIRS[0], bars(issued, True), scored_at)
        measured = self.ledger.metrics(PAIRS[0], scored_at)
        self.assertEqual(measured['evaluated'], 1)
        self.assertEqual(measured['model_accuracy'], 1)
        self.assertLess(measured['model_brier'], measured['baseline_brier'])
        self.assertEqual(self.ledger.metrics(PAIRS[1], scored_at)['recorded'], 0)
