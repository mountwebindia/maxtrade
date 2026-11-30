import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from maxtrade.historical import audit_gaps, four_hour_coverage, ingest, parse_candles, quality_report
from maxtrade.historical_features import causal_features, evaluate, forward_outcomes, historical_context, load_dataset


class HistoricalTests(unittest.TestCase):
    def test_prediction_benchmark_known_outcomes_and_boundaries(self):
        from maxtrade.training import prediction_benchmark
        records = [{'probability': probability, 'baseline': .5, 'net_return': outcome,
                    'regime': regime} for probability, outcome, regime in
                   [(0, -.02, 'DOWNTREND'), (.2, -.01, 'MIXED'),
                    (.8, .03, 'UPTREND'), (1, .04, 'UPTREND')]]
        benchmark = prediction_benchmark(records)
        self.assertAlmostEqual(benchmark['brier'], .02)
        self.assertAlmostEqual(benchmark['baseline_brier'], .25)
        self.assertAlmostEqual(benchmark['brier_skill'], .92)
        self.assertEqual(benchmark['comparison'], 'LOWER BRIER THAN BASELINE')
        self.assertEqual([entry['samples'] for entry in benchmark['reliability']], [1, 1, 0, 0, 2])
        self.assertEqual(benchmark['by_regime']['UPTREND']['samples'], 2)
        self.assertEqual(benchmark['selected_samples'], 2)
        self.assertAlmostEqual(benchmark['selected_mean_net_return_pct'], 3.5)
        self.assertAlmostEqual(benchmark['all_mean_net_return_pct'], 1)
        self.assertFalse(benchmark['execution_enabled'])
        self.assertIsNone(prediction_benchmark([])['brier'])
        perfect_baseline = prediction_benchmark([dict(records[0], baseline=0)])
        self.assertIsNone(perfect_baseline['brier_skill'])
        poor = prediction_benchmark([dict(records[0], probability=1)])
        self.assertLess(poor['brier_skill'], 0)
        self.assertEqual(poor['comparison'], 'NO BRIER IMPROVEMENT')
        self.assertIsNone(prediction_benchmark([records[0]])['selected_mean_net_return_pct'])
        for field, value in [('probability', 1.1), ('baseline', -1), ('net_return', float('nan'))]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                prediction_benchmark([dict(records[0], **{field: value})])

    def test_training_registry_freezes_forecasts_and_scores_only_mature_predictions(self):
        import math
        from unittest.mock import patch
        from maxtrade.training import train_shadow
        bars = []
        for index in range(1207):
            price = 100 + 12 * math.sin(index / 12) + index * .01
            bars.append({'time': index * 86400000, 'open': price, 'close': price + .1,
                         'high': price + 2, 'low': price - 2, 'volume': 100 + index % 11})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database, registry = root / 'history.sqlite3', root / 'models.sqlite3'
            with sqlite3.connect(database) as connection:
                connection.execute('CREATE TABLE historical_reports '
                                   '(product TEXT,interval TEXT,start INTEGER,end INTEGER,report TEXT)')
                for count in (1200, 1207):
                    saved = {'generated': datetime.fromtimestamp(count * 86400, timezone.utc).isoformat(),
                             'pages': []}
                    connection.execute('INSERT INTO historical_reports VALUES (?,?,?,?,?)',
                                       ('BTC-USD', '1d', 0, count * 86400, json.dumps(saved)))
            with patch('maxtrade.training.load_dataset', return_value=(bars[:1200],
                       {'dataset_sha256': 'first'})):
                now = datetime.fromtimestamp(1200 * 86400 + 3600, timezone.utc)
                first = train_shadow(database, registry, 'BTC-USD', 0, 1200 * 86400, now)
                repeated = train_shadow(database, registry, 'BTC-USD', 0, 1200 * 86400, now)
            self.assertEqual(first['model_id'], repeated['model_id'])
            self.assertEqual(first['prospective_samples'], 0)
            self.assertEqual(first['out_of_sample_benchmark'], repeated['out_of_sample_benchmark'])
            with patch('maxtrade.training.load_dataset', return_value=(bars,
                       {'dataset_sha256': 'second'})):
                mature = train_shadow(database, registry, 'BTC-USD', 0, 1207 * 86400,
                                      now + timedelta(days=7))
            self.assertEqual(mature['prospective_samples'], 1)
            self.assertFalse(mature['promotion_allowed'])
            with patch('maxtrade.training.load_dataset', return_value=(bars[:1200],
                       {'dataset_sha256': 'first'})):
                replayed = train_shadow(database, registry, 'BTC-USD', 0, 1200 * 86400, now)
            self.assertEqual(replayed['prospective_samples'], 0)
            self.assertIsNone(replayed['prospective_brier'])
            with sqlite3.connect(registry) as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM models').fetchone()[0], 2)
                self.assertEqual(connection.execute('SELECT count(*) FROM forecasts').fetchone()[0], 2)
            self.assertEqual(registry.stat().st_mode & 0o077, 0)

    def test_training_is_purged_and_shadow_only(self):
        import math
        from maxtrade.training import fit_candidate
        bars = []
        for index in range(1200):
            price = 100 + 12 * math.sin(index / 12) + index * .01
            bars.append({'time': index * 86400000, 'open': price, 'close': price + .1,
                         'high': price + 2, 'low': price - 2, 'volume': 100 + index % 11})
        report, outcomes = fit_candidate(bars, datetime.fromtimestamp(1200 * 86400, timezone.utc))
        self.assertFalse(report['execution_enabled'])
        self.assertEqual(len(report['walk_forward']), 3)
        for window in report['walk_forward']:
            self.assertLess(window['train_last_maturity_ms'], window['test_start_ms'])
        benchmark = report['out_of_sample_benchmark']
        count = sum(window['test_samples'] for window in report['walk_forward'])
        self.assertEqual(benchmark['samples'], count)
        self.assertAlmostEqual(benchmark['brier'], sum(
            window['brier'] * window['test_samples'] for window in report['walk_forward']) / count)
        self.assertAlmostEqual(benchmark['baseline_brier'], sum(
            window['baseline_brier'] * window['test_samples'] for window in report['walk_forward']) / count)
        self.assertEqual(sum(bin_report['samples'] for bin_report in benchmark['reliability']), count)
        self.assertEqual(sum(regime['samples'] for regime in benchmark['by_regime'].values()), count)
        changed = [dict(bar) for bar in bars]
        for bar in changed[-200:]:
            for field in ('open', 'high', 'low', 'close'):
                bar[field] *= 1.25
        revised, _ = fit_candidate(changed, datetime.fromtimestamp(1200 * 86400, timezone.utc))
        self.assertEqual(report['walk_forward'][0], revised['walk_forward'][0])
        self.assertTrue(0 <= report['probability_positive_net_return'] <= 1)
        self.assertEqual(outcomes['maturity'].iloc[199], 206 * 86400000)
        with self.assertRaisesRegex(ValueError, 'completed'):
            fit_candidate(bars, datetime.fromtimestamp(1199 * 86400, timezone.utc))

    def test_gap_audit_is_fresh_and_preserves_original_history(self):
        session = Mock()
        row = [0, 99, 102, 100, 101, 10]
        session.get.return_value = Mock(status_code=200, content=json.dumps([row]).encode())
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite3"
            original = ingest("BTC-USD", "1h", 0, 7200, database, session)
            session.get.return_value = Mock(status_code=200, content=json.dumps([row, [3600, 99, 102, 100, 101, 10]]).encode())
            audit = audit_gaps("BTC-USD", "1h", 0, 7200, database, session)
            self.assertEqual(audit["status"], "RECOVERABLE")
            self.assertEqual(len(audit["checks"][0]["recovered_bars"]), 1)
            self.assertFalse(audit["original_dataset_modified"])
            self.assertEqual(ingest("BTC-USD", "1h", 0, 7200, database, session)["pages"], original["pages"])
            session.get.return_value = Mock(status_code=200, content=json.dumps([row]).encode())
            self.assertEqual(audit_gaps("BTC-USD", "1h", 0, 7200, database, session)["status"], "GAPS_REMAIN")
            revised = [0, 99, 102, 100, 100, 10]
            session.get.return_value = Mock(status_code=200, content=json.dumps([revised]).encode())
            self.assertEqual(audit_gaps("BTC-USD", "1h", 0, 7200, database, session)["status"], "REVISIONS_DETECTED")
            self.assertEqual(session.get.call_count, 4)
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM historical_candles").fetchone()[0], 1)
                self.assertEqual(connection.execute("SELECT count(*) FROM historical_gap_audits").fetchone()[0], 3)
                connection.execute("UPDATE historical_pages SET raw=?", (b"[]",))
            with self.assertRaisesRegex(ValueError, "checksum"):
                audit_gaps("BTC-USD", "1h", 0, 7200, database, session)

    def test_shadow_context_rejects_future_retrieval_and_staleness(self):
        now = datetime.now(timezone.utc)
        end = int(now.timestamp()) // 86400 * 86400
        start = end - 240 * 86400
        session = Mock()
        session.get.return_value = Mock(status_code=200, content=json.dumps([
            [start + index * 86400, 99 + index, 102 + index, 100 + index, 101 + index, 10]
            for index in range(240)]).encode())
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite3"
            ingest("BTC-USD", "1d", start, end, database, session)
            context = historical_context(database, "B-BTC_USDT", now + timedelta(minutes=1))
            self.assertEqual(context["regime"], "UPTREND")
            self.assertFalse(context["execution_enabled"])
            self.assertIsNone(context["calibrated_probability"])
            self.assertEqual(context["prior_same_regime_five_day_outcomes"]["trades"], 8)
            with self.assertRaisesRegex(ValueError, "retrieved before"):
                historical_context(database, "BTC", datetime.fromtimestamp(end, timezone.utc))
            with self.assertRaisesRegex(ValueError, "stale"):
                historical_context(database, "BTC", now + timedelta(days=3))

    def test_four_hour_coverage_requires_every_hour_without_gap_fill(self):
        bars = [{"time": index * 3600000, "open": 100, "high": 102,
                 "low": 99, "close": 101, "volume": 10} for index in range(8)]
        self.assertEqual(four_hour_coverage(bars, 0, 28800)["observed_bars"], 2)
        report = four_hour_coverage(bars[:2] + bars[3:], 0, 28800)
        self.assertEqual(report["missing_ranges_seconds"], [[0, 14400]])
        self.assertEqual(report["coverage_pct"], 50)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            four_hour_coverage(bars + bars[:1], 0, 28800)
        with self.assertRaisesRegex(ValueError, "aligned"):
            four_hour_coverage(bars, 3600, 28800)

    def test_parser_order_dedup_bounds_and_validation(self):
        row = [86400, 99, 102, 100, 101, 10]
        bars = parse_candles([row, [0, 99, 102, 100, 101, 10], row], 86400, 172800, 86400)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["time"], 86400000)
        for bad in [[86401, 99, 102, 100, 101, 10], [86400, 99, 102, 100, 101, -1],
                    [86400, 99, 102, 200, 101, 10], [86400, 99, 102, 100, float("nan"), 10]]:
            with self.assertRaises(ValueError):
                parse_candles([bad], 86400, 172800, 86400)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse_candles([row, [86400, 99, 102, 100, 100, 10]], 86400, 172800, 86400)

    def test_report_counts_leading_internal_and_trailing_gaps(self):
        report = quality_report([{"time": 86400000}, {"time": 259200000}], 0, 432000, 86400)
        self.assertEqual(report["missing_ranges_seconds"], [[0, 86400], [172800, 259200], [345600, 432000]])
        self.assertEqual(report["coverage_pct"], 40)
        self.assertEqual(report["status"], "INCOMPLETE")

    def test_ingestion_paginates_and_resumes_without_network(self):
        session = Mock()
        session.get.side_effect = [Mock(status_code=200, content=json.dumps([
            [index * 86400, 99, 102, 100, 101, 10] for index in range(301)]).encode()),
            Mock(status_code=200, content=b'[[25920000,99,102,100,101,10]]')]
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite3"
            report = ingest("BTC-USD", "1d", 0, 301 * 86400, database, session)
            self.assertEqual(report["status"], "COMPLETE")
            self.assertEqual(len(report["pages"]), 2)
            self.assertEqual(session.get.call_count, 2)
            again = ingest("BTC-USD", "1d", 0, 301 * 86400, database, session)
            self.assertEqual(again["pages"], report["pages"])
            self.assertEqual(session.get.call_count, 2)
            bars, manifest = load_dataset(database, "BTC-USD", "1d", 0, 301 * 86400)
            self.assertEqual(len(bars), 301)
            self.assertEqual(len(manifest["dataset_sha256"]), 64)

    def test_features_are_causal_and_outcomes_are_separate(self):
        bars = [{"time": index * 86400000, "open": 100 + index, "high": 102 + index,
                 "low": 99 + index, "close": 101 + index, "volume": 10} for index in range(240)]
        features = causal_features(bars)
        prefix = causal_features(bars[:220])
        self.assertTrue(features.iloc[:220].equals(prefix))
        self.assertFalse(features.iloc[198]["ready"])
        self.assertEqual(features.iloc[199]["regime"], "UPTREND")
        self.assertNotIn("net_return", features.columns)
        labels = forward_outcomes(bars, horizon=5, fee_bps=0, slippage_bps=0)
        self.assertAlmostEqual(labels.iloc[0]["net_return"], 106 / 101 - 1)
        self.assertEqual(labels.iloc[0]["matures_at_ms"], 6 * 86400000)
        self.assertTrue(labels.tail(5)["net_return"].isna().all())
        self.assertLess(forward_outcomes(bars).iloc[0]["net_return"], labels.iloc[0]["net_return"])
        with self.assertRaisesRegex(ValueError, "contiguous"):
            causal_features(bars[:100] + bars[101:])

    def test_provider_error_and_invalid_range(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite3"
            session = Mock()
            session.get.return_value = Mock(status_code=429)
            with self.assertRaisesRegex(ValueError, "429"):
                ingest("ETH-USD", "1d", 0, 86400, database, session)
            with self.assertRaisesRegex(ValueError, "aligned"):
                ingest("BTC-USD", "1d", 1, 86400, database, session)

    def test_evaluation_purges_boundaries_and_excludes_future_windows(self):
        bars = [{"time": index * 86400000, "open": 100 + index, "high": 102 + index,
                 "low": 99 + index, "close": 101 + index, "volume": 10} for index in range(1000)]
        report = evaluate(bars, {"dataset_sha256": "fixture"})
        self.assertEqual(len(report["windows"]), 5)
        self.assertEqual(report["windows"][0]["eligible_decisions"], 45)
        self.assertEqual(report["windows"][0]["purged_or_unmatured"], 5)
        self.assertEqual(report["windows"][0]["policies"]["UPTREND"]["trades"], 9)
        mutated = [dict(bar) for bar in bars]
        for bar in mutated[800:]:
            for field in ("open", "high", "low", "close"):
                bar[field] *= 2
        self.assertEqual(report["windows"][:4], evaluate(mutated, {})["windows"][:4])
        self.assertFalse(report["execution_enabled"])
        self.assertFalse(report["model_trained"])

    def test_interrupted_download_resumes_and_corruption_fails_closed(self):
        session = Mock()
        page = json.dumps([[index * 86400, 99, 102, 100, 101, 10] for index in range(301)]).encode()
        session.get.side_effect = [Mock(status_code=200, content=page), Mock(status_code=429)]
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite3"
            with self.assertRaisesRegex(ValueError, "429"):
                ingest("BTC-USD", "1d", 0, 301 * 86400, database, session)
            session.get.side_effect = [Mock(status_code=200, content=b'[[25920000,99,102,100,101,10]]')]
            report = ingest("BTC-USD", "1d", 0, 301 * 86400, database, session)
            self.assertEqual(report["status"], "COMPLETE")
            self.assertEqual(session.get.call_count, 3)
            with sqlite3.connect(database) as connection:
                connection.execute("UPDATE historical_pages SET raw=? WHERE start=0", (b"[]",))
            with self.assertRaisesRegex(ValueError, "checksum"):
                load_dataset(database, "BTC-USD", "1d", 0, 301 * 86400)
            with self.assertRaisesRegex(ValueError, "checksum"):
                ingest("BTC-USD", "1d", 0, 301 * 86400, database, session)

    def test_missing_history_cannot_enter_evaluation(self):
        session = Mock()
        session.get.return_value = Mock(status_code=200, content=b'[[0,99,102,100,101,10]]')
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite3"
            self.assertEqual(ingest("ETH-USD", "1d", 0, 172800, database, session)["status"], "INCOMPLETE")
            with self.assertRaisesRegex(ValueError, "coverage"):
                load_dataset(database, "ETH-USD", "1d", 0, 172800)

class HistoryRefreshTests(unittest.TestCase):
    def test_manual_refresh_is_daily_bounded_and_requires_complete_coverage(self):
        from pathlib import Path
        from unittest.mock import patch
        from maxtrade.historical_features import refresh_daily_history

        now = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)
        end = int(now.timestamp()) // 86400 * 86400
        database = Path('test-data.sqlite3')
        with patch('maxtrade.historical_features.ingest') as ingest, \
             patch('maxtrade.historical_features.historical_context') as context:
            ingest.return_value = {'status': 'INCOMPLETE'}
            with self.assertRaisesRegex(ValueError, 'incomplete daily history'):
                refresh_daily_history(database, 'B-BTC_USDT', now)
            ingest.assert_called_once_with('BTC-USD', '1d', end - 425 * 86400, end, database)
            context.assert_not_called()
            ingest.return_value = {'status': 'COMPLETE'}
            self.assertIs(refresh_daily_history(database, 'ETH', now), context.return_value)
            self.assertEqual(context.call_args.args[:2], (database, 'ETH'))
            ingest.reset_mock()
            with self.assertRaises(ValueError):
                refresh_daily_history(database, 'B-SOL_USDT', now)
            ingest.assert_not_called()
