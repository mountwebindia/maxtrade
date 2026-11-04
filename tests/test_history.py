import tempfile
import unittest
from pathlib import Path

from maxtrade.history import ScanHistory
from maxtrade.accuracy import evaluate_prediction, daily_accuracy, update_outcomes


class HistoryTests(unittest.TestCase):
    def test_futures_alert_explains_entry_exit_and_stop_for_both_sides(self):
        from datetime import datetime, timezone
        from maxtrade.notifications import crypto_signal_alert
        now = datetime(2026, 10, 5, 18, 1, tzinfo=timezone.utc)
        row = {'Pair': 'B-BTC_USDT', 'Entry': 100,
               'Signal candle time': int(now.replace(hour=17, minute=0).timestamp() * 1000)}
        for direction, stop, target, entry_text, exit_text in [
                ('LONG', 90, 120, 'Kharido (LONG entry)', 'bech kar close karo'),
                ('SHORT', 110, 80, 'Pehle becho (SHORT entry)', 'buy karke close karo')]:
            with self.subTest(direction=direction):
                alert = crypto_signal_alert('Futures', '1h', dict(row, Signal=direction, Stop=stop, Target=target), now)
                self.assertIsNotNone(alert)
                message = alert['message']
                self.assertIn(f'{entry_text}: 100', message)
                self.assertIn(f'Profit book: {target} par {exit_text}', message)
                self.assertIn(f'Stop-loss / SL: {stop} par {exit_text}', message)
                self.assertIn('reference prices', message)
                self.assertIn('Valid until:', message)

    def test_options_accuracy_view_does_not_show_net_profit_or_shadow_metrics(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_string('''
from types import SimpleNamespace
from maxtrade.accuracy import render_daily_accuracy
records = [dict(scan_id=1, created_at='2026-10-05T18:01:00+00:00', product='Options',
                pair='BTC-TEST-C', action='WATCH CALL', status='WIN', start_ms=1791226800000,
                stop=90, target=120, result_json=None, underlying_currency='BTC')]
render_daily_accuracy(SimpleNamespace(predictions=lambda: records))
''').run(timeout=15)
        app.radio(key='accuracy_product').set_value('Options').run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[0].value.iloc[0]['Underlying target accuracy %'], 100)
        self.assertFalse(any('net' in column.lower() for column in app.dataframe[0].value.columns))
        self.assertEqual(app.dataframe[1].value.iloc[0]['Underlying stop USD'], 90)
        self.assertEqual(len(app.dataframe), 2)
        self.assertTrue(any('not option premium profit' in caption.value for caption in app.caption))

    def test_daily_notification_keeps_crypto_categories_separate(self):
        from datetime import datetime, timezone
        from unittest.mock import Mock
        from maxtrade.notifications import save_daily_summary
        history, ledger = Mock(), Mock()
        history.predictions.return_value = [
            dict(product=product, status=status, created_at='2026-10-05T18:00:00+00:00')
            for product, status in [('Spot', 'WIN'), ('Futures', 'LOSS'), ('Options', 'EXPIRED')]]
        ledger.performance.return_value = {'daily': []}
        save_daily_summary(history, ledger, datetime(2026, 10, 6, tzinfo=timezone.utc))
        message = history.save_alert.call_args.args[3]
        self.assertIn('Spot | Technical target accuracy: 100.00%', message)
        self.assertIn('Futures | Technical target accuracy: 0.00%', message)
        self.assertIn('Options (underlying only, not premium P&L) | Technical target accuracy: 0.00%', message)

    def test_invalid_derivative_evidence_never_queues_an_alert(self):
        from datetime import datetime, timezone
        from maxtrade.notifications import crypto_signal_alert
        now = datetime(2026, 10, 5, 18, 1, tzinfo=timezone.utc)
        row = {'Pair': 'B-BTC_USDT', 'Signal': 'SHORT', 'Entry': 100, 'Stop': 110,
               'Target': 80, 'Signal candle time': int(now.replace(hour=17, minute=0).timestamp() * 1000)}
        self.assertIsNotNone(crypto_signal_alert('Futures', '1h', row, now))
        for change in [{'Signal': 'NO TRADE'}, {'Stop': 90}, {'Target': float('nan')},
                       {'Entry': None}, {'Signal candle time': int(now.timestamp() * 1000)},
                       {'Signal candle time': row['Signal candle time'] + 1}]:
            with self.subTest(change=change):
                self.assertIsNone(crypto_signal_alert('Futures', '1h', dict(row, **change), now))
        self.assertIsNone(crypto_signal_alert('Futures', '1h', row, now.replace(tzinfo=None)))
        self.assertIsNone(crypto_signal_alert('Indian Futures', '1h', row, now))

    def test_options_outcomes_use_deribit_direction_without_premium_returns(self):
        from unittest.mock import Mock, patch
        from maxtrade.accuracy import update_outcomes
        start = 3600000
        for action, stop, target, opening, high, low in [
                ('WATCH CALL', 90, 120, 100, 125, 95), ('WATCH PUT', 120, 90, 100, 105, 85),
                ('CALL BUY', 90, 120, 100, 125, 95), ('PUT BUY', 120, 90, 100, 105, 85)]:
            with self.subTest(action=action):
                history, coindcx = Mock(), Mock()
                record = dict(fingerprint='test', product='Options', pair='BTC-TEST',
                              underlying_currency='BTC', accuracy_basis='options-underlying-v1',
                              status='PENDING', action=action, start_ms=start, stop=stop, target=target)
                history.predictions.return_value = [record]
                with patch('maxtrade.options.DeribitClient') as deribit:
                    deribit.return_value.underlying_candles.return_value = [
                        dict(time=start, open=opening, high=high, low=low, close=100)]
                    self.assertEqual(update_outcomes(history, coindcx, start + 3600000), [])
                deribit.return_value.underlying_candles.assert_called_once_with('BTC', '1h', count=480)
                deribit.return_value.session.close.assert_called_once()
                coindcx.futures_candles.assert_not_called()
                coindcx.spot_candles.assert_not_called()
                outcome = history.save_outcome.call_args.args[1]
                self.assertEqual(outcome['status'], 'WIN')
                self.assertEqual(outcome['accuracy_basis'], 'options-underlying-v1')
                self.assertNotIn('net_return_pct', outcome)
                self.assertNotIn('cost_model', outcome)

    def test_derivative_alerts_are_fresh_deduplicated_and_crypto_only(self):
        from datetime import datetime, timezone, timedelta
        from unittest.mock import patch
        from maxtrade.notifications import deliver_notifications
        from maxtrade.settings import TelegramConfig
        now = datetime(2026, 10, 5, 18, 1, tzinfo=timezone.utc)
        row = {'Pair': 'B-BTC_USDT', 'Signal': 'LONG', 'Entry': 100, 'Stop': 90,
               'Target': 120, 'Signal candle time': int(now.replace(hour=17, minute=0).timestamp() * 1000)}
        history = ScanHistory(self.path)
        for product in ['Futures', 'Futures', 'Indian Futures', 'Spot']:
            history.save(product, '1h', 1, now.isoformat(), [row])
        history.save('Futures', '1h', 1, (now + timedelta(hours=1)).isoformat(), [row])
        history.save('Futures', '1h', 1, now.isoformat(), [dict(row, Signal='NO TRADE')])
        self.assertEqual(len(history.recent_alerts()), 1)
        configuration = TelegramConfig('fake-token', 'fake-chat')
        with patch('maxtrade.notifications.send_message') as send:
            deliver_notifications(history, configuration, now)
            deliver_notifications(ScanHistory(self.path), configuration, now)
        self.assertEqual(send.call_count, 1)
        self.assertIn('LONG | Crypto Futures | 1h', send.call_args.args[1])
        self.assertIn('SL: 90', send.call_args.args[1])
        self.assertNotIn('Sirf PAPER simulation', send.call_args.args[1])

    def test_option_contract_alerts_share_one_underlying_accuracy_sample(self):
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 10, 5, 18, 1, tzinfo=timezone.utc)
        row = {'Pair': 'BTC-TEST-C', 'Market': 'BTC-TEST-C', 'Source': 'Deribit',
               'Signal': 'WATCH CALL', 'Type': 'CALL', 'Underlying currency': 'BTC',
               'Underlying trend': 'LONG', 'Underlying entry': 100, 'Underlying stop': 90,
               'Underlying target': 120, 'Bid': .02, 'Ask': .021, 'Strike USD': 100,
               'Quote UTC': now.isoformat(), 'Expiry UTC': (now + timedelta(days=14)).isoformat(),
               'Signal candle time': int(now.replace(hour=17, minute=0).timestamp() * 1000)}
        history = ScanHistory(self.path)
        history.save('Options', '1h', 2, now.isoformat(), [row, dict(row, Pair='BTC-OTHER-C', Market='BTC-OTHER-C')])
        history.save('Options', '1h', 1, now.isoformat(), [row])
        history.save('Options', '1h', 1, now.isoformat(), [dict(row, Pair='BTC-STALE-C', Market='BTC-STALE-C',
                     **{'Quote UTC': (now - timedelta(minutes=6)).isoformat()})])
        self.assertEqual(len(history.recent_alerts()), 2)
        self.assertIn('not CALL/PUT buy approval', history.recent_alerts()[0]['message'])
        self.assertIn('Underlying levels option ke kharidne/bechne ke prices nahi hain', history.recent_alerts()[0]['message'])
        self.assertNotIn('Kharido (LONG entry)', history.recent_alerts()[0]['message'])
        predictions = history.predictions()
        self.assertEqual(len(predictions), 1)
        self.assertEqual(predictions[0]['action'], 'WATCH CALL')
        self.assertEqual(predictions[0]['underlying_currency'], 'BTC')
        self.assertEqual(predictions[0]['accuracy_basis'], 'options-underlying-v1')
        self.assertEqual(history.claim_notifications('test', now + timedelta(minutes=5)), [])

    def test_accuracy_view_separates_crypto_categories(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_string('''
from types import SimpleNamespace
from maxtrade.accuracy import render_daily_accuracy
base = dict(scan_id=1, created_at='2026-10-05T18:01:00+00:00', pair='BTC',
            action='LONG', start_ms=1791226800000, stop=90, target=120,
            result_json=None, quality=None, interval='1h')
records = [dict(base, product='Spot', status='WIN'),
           dict(base, product='Futures', status='LOSS')]
render_daily_accuracy(SimpleNamespace(predictions=lambda: records))
''').run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[0].value.iloc[0]['Target accuracy %'], 100)
        app.radio(key='accuracy_product').set_value('Futures').run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[0].value.iloc[0]['Target accuracy %'], 0)
        self.assertEqual(set(app.dataframe[1].value['Product']), {'Futures'})
        app.radio(key='accuracy_product').set_value('Options').run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe), 0)
        self.assertIn('Options: no trackable predictions', app.info[0].value)

    def test_premium_buy_alerts_identify_currency_and_validate_saved_levels(self):
        from datetime import datetime, timezone, timedelta
        from unittest.mock import patch
        from maxtrade.options import premium_plan
        from maxtrade.notifications import crypto_signal_alert, deliver_notifications
        from maxtrade.settings import TelegramConfig
        now = datetime(2026, 10, 5, 18, 1, tzinfo=timezone.utc)
        history = ScanHistory(self.path)
        for currency, side, direction, stop, target, delta in (
                ('BTC', 'CALL', 'LONG', 90, 120, .5), ('ETH', 'PUT', 'SHORT', 110, 80, -.5)):
            row = {'Pair': f'{currency}-TEST-{side[0]}', 'Market': f'{currency}-TEST-{side[0]}',
                   'Source': 'Deribit', 'Signal': f'{side} BUY', 'Type': side,
                   'Underlying currency': currency, 'Premium currency': currency,
                   'Underlying trend': direction, 'Underlying entry': 100, 'Underlying stop': stop,
                   'Underlying target': target, 'Underlying price USD': 100, 'IV %': 40,
                   'Bid': .02, 'Ask': .021, 'Strike USD': 100, 'Delta': delta,
                   'Open interest': 100, '24h volume': 20, 'Bid size': 1, 'Ask size': 1,
                   'Quote UTC': now.isoformat(), 'Expiry UTC': (now + timedelta(days=14)).isoformat(),
                   'Minimum expiry days': 3, 'Premium rank': 1,
                   'Signal candle time': int(now.replace(hour=17, minute=0).timestamp() * 1000)}
            row.update(premium_plan(row))
            alert = crypto_signal_alert('Options', '1h', row, now)
            self.assertIsNotNone(alert)
            self.assertIn(f'{currency} | Deribit | {row["Pair"]}', alert['message'])
            self.assertIn(f'Kharido ({side} premium): 0.021 {currency}', alert['message'])
            self.assertIn('Profit book (modeled)', alert['message'])
            self.assertIn('full premium loss possible', alert['message'])
            self.assertEqual(alert['stop'], stop)
            self.assertNotIn('premium entry/SL/TP available nahi', alert['message'])
            for change in ({'Entry': .01}, {'Target': float('nan')}, {'Premium model': None},
                           {'Expiry UTC': (now + timedelta(days=2)).isoformat()},
                           {'Minimum expiry days': 15}, {'Open interest': 0}, {'Bid size': 0},
                           {'Quote UTC': (now - timedelta(minutes=6)).isoformat()}):
                self.assertIsNone(crypto_signal_alert('Options', '1h', {**row, **change}, now))
            history.save('Options', '1h', 1, now.isoformat(), [row])
            history.save('Options', '1h', 1, now.isoformat(), [row])
        self.assertEqual(len(history.recent_alerts()), 2)
        self.assertEqual(len(history.predictions()), 2)
        self.assertEqual({record['accuracy_basis'] for record in history.predictions()}, {'options-underlying-v1'})
        with patch('maxtrade.notifications.send_message') as send:
            deliver_notifications(history, TelegramConfig('fake-token', 'fake-chat'), now)
            deliver_notifications(history, TelegramConfig('fake-token', 'fake-chat'), now)
        self.assertEqual(send.call_count, 2)

    def test_confidence_requires_prior_available_nonoverlapping_comparable_outcomes(self):
        import json
        from maxtrade.quality import prior_confidence, forward_validation, QUALITY_VERSION, HORIZON_MS
        current = {'product': 'Spot', 'pair': 'BTC', 'interval': '1h', 'action': 'LONG',
                   'quality': {'version': QUALITY_VERSION, 'regime': 'UPTREND', 'candidate_action': 'LONG'}}
        records = [dict(current, start_ms=index * HORIZON_MS, status='WIN', result_json=json.dumps({
            'cost_model': 'fixed-notional-v1', 'net_return_pct': 1,
            'evaluated_at_ms': (index + 1) * HORIZON_MS})) for index in range(31)]
        self.assertFalse(prior_confidence(records, current, 29 * HORIZON_MS)['available'])
        estimate = prior_confidence(records, current, 30 * HORIZON_MS)
        self.assertEqual(estimate['samples'], 30)
        self.assertTrue(estimate['available'])
        self.assertLess(estimate['wilson_95_low'], 1)
        self.assertAlmostEqual(estimate['wilson_95_high'], 1)
        overlapping = dict(records[0], start_ms=HORIZON_MS // 2)
        different_market = dict(records[0], pair='ETH')
        self.assertEqual(prior_confidence(records + [overlapping, different_market], current, 30 * HORIZON_MS)['samples'], 30)
        delayed = [dict(record, result_json=json.dumps({'cost_model': 'fixed-notional-v1',
                    'net_return_pct': 1, 'evaluated_at_ms': 100 * HORIZON_MS})) for record in records]
        self.assertEqual(prior_confidence(delayed, current, 30 * HORIZON_MS)['samples'], 0)
        folds = forward_validation(records)
        self.assertEqual(folds[0]['Calibration samples'], 0)
        self.assertEqual(folds[1]['Calibration samples'], 1)
        self.assertEqual(folds[1]['Brier score'], 0)
        crossing = dict(records[0], start_ms=30 * HORIZON_MS - HORIZON_MS // 2)
        self.assertEqual(sum(row['Baseline samples'] for row in forward_validation(records + [crossing])), 31)

    def test_prediction_evidence_round_trip_preserves_original_snapshot(self):
        history = ScanHistory(self.path)
        from datetime import datetime
        candle = int(datetime.fromisoformat('2026-10-05T17:00:00+00:00').timestamp() * 1000)
        evidence = {'version': 'test', 'regime': 'CHOP', 'candidate_action': 'NO TRADE'}
        history.save('Spot', '1h', 1, '2026-10-05T18:01:00+00:00', [{'Pair': 'BTC',
                     'Signal': 'LONG', 'Signal candle time': candle, 'Stop': 90, 'Target': 120, 'Quality': evidence}])
        prediction = ScanHistory(self.path).predictions()[0]
        self.assertEqual(prediction['quality'], evidence)
        self.assertEqual(prediction['interval'], '1h')

    def test_net_outcomes_include_costs_expiry_and_keep_legacy_unscored(self):
        import json
        from maxtrade.accuracy import modeled_return
        for long in (True, False):
            result = modeled_return(100, 100, long)
            self.assertLess(result['net_return_pct'], -0.29)
            self.assertEqual(result['gross_return_pct'], 0)
        hour = 3600000
        bars = [{'time': index * hour, 'open': 100, 'close': 100, 'low': 95, 'high': 105}
                for index in range(24)]
        expired = evaluate_prediction({'start_ms': 0, 'action': 'LONG', 'stop': 90, 'target': 120}, bars, 24 * hour)
        self.assertEqual(expired['status'], 'EXPIRED')
        self.assertEqual(expired['exit'], 100)
        self.assertLess(expired['net_return_pct'], 0)
        records = [{'created_at': '2026-10-07', 'status': 'EXPIRED', 'result_json': json.dumps(expired)},
                   {'created_at': '2026-10-07', 'status': 'WIN', 'result_json': None}]
        summary = daily_accuracy(records)[0]
        self.assertEqual(summary['Net samples'], 1)
        self.assertEqual(summary['Net win rate %'], 0)
        self.assertLess(summary['Mean net outcome %'], 0)

    def test_rejection_summary_excludes_manual_and_approved_and_deduplicates_reasons(self):
        history = ScanHistory(self.path)
        report = {'created_at': '2026-10-07T01:00:00+00:00', 'symbol': 'B-BTC_USDT',
                  'paper_policy': 'autonomous-paper-v1', 'decision': 'NO TRADE',
                  'blockers': ['stale', 'stale', 'AI veto']}
        history.save_research(report)
        history.save_research(dict(report, decision='BUY'))
        history.save_research(dict(report, paper_policy='manual'))
        rows = history.rejection_summary()
        self.assertEqual({item['Reason'] for item in rows}, {'stale', 'AI veto'})
        self.assertTrue(all(item['Assessments'] == 1 for item in rows))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "nested" / "history.sqlite3"

    def test_round_trip_survives_new_store_and_preserves_nulls(self):
        rows = [{"Market": "BTCUSDT", "Signal": "LONG", "Entry": 100.0},
                {"Market": "BAD", "Signal": "DATA ERROR", "Entry": None}]
        scan_id = ScanHistory(self.path).save("Spot", "1h", 5, "2026-10-05T18:00:00+00:00", rows)
        reopened = ScanHistory(self.path)
        snapshot = reopened.load(scan_id)
        self.assertEqual(snapshot["results"], rows)
        self.assertEqual(snapshot["product"], "Spot")
        self.assertEqual(snapshot["requested_limit"], 5)
        summary = reopened.recent()[0]
        self.assertEqual(summary["markets"], 2)
        self.assertEqual(summary["longs"], 1)
        self.assertEqual(summary["errors"], 1)

    def test_lists_newest_first_and_limits_history(self):
        history = ScanHistory(self.path)
        first = history.save("Spot", "1h", 5, "earlier", [])
        second = history.save("Futures", "4h", 10, "later", [])
        self.assertEqual([row["id"] for row in history.recent()], [second, first])
        self.assertEqual(len(history.recent(limit=1)), 1)

    def test_missing_scan_returns_none(self):
        self.assertIsNone(ScanHistory(self.path).load(999))

    def test_invalid_nonfinite_payload_is_not_saved(self):
        history = ScanHistory(self.path)
        with self.assertRaises(ValueError):
            history.save("Spot", "1h", 5, "now", [{"Price": float("nan")}])
        self.assertEqual(history.recent(), [])

    def test_forward_predictions_deduplicate_and_preserve_final_outcomes(self):
        history = ScanHistory(self.path)
        from datetime import datetime
        candle = int(datetime.fromisoformat("2026-10-05T17:00:00+00:00").timestamp() * 1000)
        rows = [{"Pair": "B-BTC_USDT", "Signal": "LONG", "Signal candle time": candle,
                 "Stop": 90, "Target": 120}]
        for timestamp in ["2026-10-05T18:01:00+00:00", "2026-10-05T18:05:00+00:00"]:
            history.save("Spot", "1h", 5, timestamp, rows)
        record = history.predictions()[0]
        self.assertEqual(len(history.predictions()), 1)
        self.assertEqual(record["start_ms"], candle + 2 * 3600000)
        history.save_outcome(record["fingerprint"], {"status": "WIN"})
        history.save_outcome(record["fingerprint"], {"status": "LOSS"})
        self.assertEqual(ScanHistory(self.path).predictions()[0]["status"], "WIN")

    def test_outcomes_ties_gaps_expiry_short_and_unscored_denominator(self):
        hour = 3600000
        prediction = {"start_ms": 0, "action": "LONG", "stop": 90, "target": 120}
        bar = {"time": 0, "open": 100, "close": 100, "low": 80, "high": 130}
        self.assertEqual(evaluate_prediction(prediction, [bar], hour)["status"], "LOSS")
        bar["low"] = 95
        self.assertEqual(evaluate_prediction(prediction, [bar], hour)["status"], "WIN")
        self.assertEqual(evaluate_prediction(prediction, [bar], 0)["status"], "PENDING")
        self.assertEqual(evaluate_prediction(prediction, [], hour)["status"], "DATA GAP")
        bars = [{"time": index * hour, "open": 100, "close": 100, "low": 95, "high": 105} for index in range(24)]
        self.assertEqual(evaluate_prediction(prediction, bars, 24 * hour)["status"], "EXPIRED")
        short = {"start_ms": 0, "action": "SHORT", "stop": 110, "target": 80}
        self.assertEqual(evaluate_prediction(short, [{**bar, "low": 70, "high": 105}], hour)["status"], "WIN")
        self.assertEqual(evaluate_prediction(prediction, [{**bar, "open": 125, "high": 130}], hour)["status"], "INVALID ENTRY")
        summary = daily_accuracy([{"created_at": "2026-10-05", "status": state} for state in
                                  ["WIN", "LOSS", "EXPIRED", "PENDING", "DATA GAP", "INVALID ENTRY"]])[0]
        self.assertEqual(summary["Target accuracy %"], 33.33)
        self.assertEqual(summary["Scored"], 3)

    def test_automatic_outcomes_persist_and_do_not_rescore(self):
        from datetime import datetime
        from unittest.mock import Mock
        history = ScanHistory(self.path)
        candle = int(datetime.fromisoformat("2026-10-05T17:00:00+00:00").timestamp() * 1000)
        history.save("Spot", "1h", 1, "2026-10-05T18:01:00+00:00", [{
            "Pair": "B-BTC_USDT", "Signal": "LONG", "Signal candle time": candle,
            "Stop": 90, "Target": 120}])
        start = history.predictions()[0]["start_ms"]
        client = Mock()
        client.spot_candles.return_value = [{"time": start, "open": 100, "close": 120, "low": 95, "high": 125}]
        self.assertEqual(update_outcomes(history, client, start + 3600000), [])
        self.assertEqual(ScanHistory(self.path).predictions()[0]["status"], "WIN")
        update_outcomes(history, client, start + 7200000)
        client.spot_candles.assert_called_once()

    def test_setup_alert_identity_freshness_and_research_evidence(self):
        from copy import deepcopy
        from datetime import datetime, timedelta, timezone
        from maxtrade.notifications import save_setup_alert
        now = datetime(2026, 10, 14, 12, 5, tzinfo=timezone.utc)
        history = ScanHistory(self.path)
        report = {'product': 'Spot', 'symbol': 'B-BTC_USDT', 'technical_bias': 'LONG',
                  'errors': [], 'decision': 'NO TRADE', 'blockers': ['Position cap'],
                  'quality': {'blockers': ['Low volume']},
                  'evidence': [{'interval': '1h', 'completed': True, 'event_time_kind': 'candle_close',
                                'event_time': '2026-10-14T12:00:00+00:00',
                                'expires_at': '2026-10-14T13:00:00+00:00',
                                'values': {'entry': 100, 'stop': 90, 'target': 120}}]}
        self.assertTrue(save_setup_alert(history, report, now))
        changed = deepcopy(report)
        changed['blockers'] = ['AI veto']
        self.assertTrue(save_setup_alert(ScanHistory(self.path), changed, now + timedelta(minutes=15)))
        self.assertEqual(len(history.recent_alerts()), 1)
        message = history.recent_alerts()[0]['message']
        for text in ['BUY setup', 'Research only', 'Entry: 100 | SL: 90 | TP: 120',
                     '12:00 UTC', 'Position cap', 'Low volume', 'not PAPER approval']:
            self.assertIn(text, message)
        for field, value in [('completed', False), ('event_time_kind', 'candle_open'),
                             ('event_time', 'invalid'), ('event_time', '2026-10-14T12:00:00')]:
            invalid = deepcopy(report)
            invalid['evidence'][0][field] = value
            self.assertFalse(save_setup_alert(history, invalid, now))
        for field, value in [('entry', float('nan')), ('stop', 101), ('target', 99)]:
            invalid = deepcopy(report)
            invalid['evidence'][0]['values'][field] = value
            self.assertFalse(save_setup_alert(history, invalid, now))
        self.assertFalse(save_setup_alert(history, report, now - timedelta(minutes=6)))
        self.assertFalse(save_setup_alert(history, report, now + timedelta(minutes=55)))
        self.assertFalse(save_setup_alert(history, dict(report, technical_bias='NO TRADE'), now))
        self.assertFalse(save_setup_alert(history, dict(report, errors=['Provider failed']), now))
        short = deepcopy(report)
        short['technical_bias'] = 'SHORT'
        short['evidence'][0]['values'] = {'entry': 100, 'stop': 110, 'target': 80}
        self.assertTrue(save_setup_alert(history, short, now))
        self.assertIn('SELL setup', history.recent_alerts()[0]['message'])
        self.assertEqual(len(history.recent_alerts()), 2)

    def test_expired_setup_is_not_delivered_but_paper_event_is(self):
        import json
        from datetime import datetime, timezone
        from unittest.mock import patch
        from maxtrade.notifications import deliver_notifications
        from maxtrade.settings import telegram_config
        now = datetime(2026, 10, 14, 13, tzinfo=timezone.utc)
        history = ScanHistory(self.path)
        fingerprint = 'setup-v1:' + json.dumps(['Spot', 'BTC', 'LONG', '2026-10-14T12:00:00+00:00'])
        for index in range(25):
            history.save_alert(fingerprint + str(index), '2026-10-14T12:05:00+00:00', 'BTC',
                               'Expired setup', expires_at=now.isoformat())
        history.save_alert('paper-position:1:OPEN', now.isoformat(), 'BTC', 'Paper OPEN')
        configuration = telegram_config({'TELEGRAM_BOT_TOKEN': '123:test', 'TELEGRAM_CHAT_ID': '-123'}, {})
        with patch('maxtrade.notifications.send_message') as send:
            self.assertEqual(deliver_notifications(history, configuration, now), 0)
            send.assert_called_once()
            self.assertIn('Paper OPEN', send.call_args.args[1])

    def test_existing_alert_queue_migrates_without_losing_delivery_records(self):
        import sqlite3
        self.path.parent.mkdir(parents=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute('CREATE TABLE research_alerts (id INTEGER PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, symbol TEXT NOT NULL, message TEXT NOT NULL)')
            connection.execute("INSERT INTO research_alerts VALUES (1, 'legacy', '2026-10-14T12:00:00+00:00', 'BTC', 'Paper OPEN')")
        history = ScanHistory(self.path)
        self.assertEqual(history.recent_alerts()[0]['message'], 'Paper OPEN')
        from datetime import datetime, timezone
        now = datetime(2026, 10, 14, 12, 5, tzinfo=timezone.utc)
        alert = history.claim_notifications('test', now)[0]
        self.assertIsNone(alert['expires_at'])
        history.finish_notification(alert['id'], 'test', now)
        self.assertEqual(ScanHistory(self.path).claim_notifications('test', now), [])

    def test_telegram_retries_persist_and_success_deduplicates(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        from maxtrade.notifications import deliver_notifications
        from maxtrade.settings import telegram_config
        now = datetime(2026, 10, 6, 12, tzinfo=timezone.utc)
        history = ScanHistory(self.path)
        history.save_alert('signal', now.isoformat(), 'BTC', 'Paper BUY')
        configuration = telegram_config({'TELEGRAM_BOT_TOKEN': '123:test', 'TELEGRAM_CHAT_ID': '-123'}, {})
        with patch('maxtrade.notifications.send_message', side_effect=ValueError('Delivery failed')) as send:
            self.assertEqual(deliver_notifications(history, configuration, now), 1)
            self.assertEqual(deliver_notifications(history, configuration, now), 0)
            send.assert_called_once()
        with patch('maxtrade.notifications.send_message') as send:
            self.assertEqual(deliver_notifications(ScanHistory(self.path), configuration, now + timedelta(minutes=6)), 0)
            deliver_notifications(history, configuration, now + timedelta(minutes=12))
            send.assert_called_once()
        self.assertEqual(history.notification_status()[0]['attempts'], 2)
        self.assertIsNotNone(history.notification_status()[0]['sent_at'])

    def test_telegram_errors_never_expose_token(self):
        import requests
        from unittest.mock import patch
        from maxtrade.notifications import send_message
        from maxtrade.settings import telegram_config
        configuration = telegram_config({'TELEGRAM_BOT_TOKEN': '123:private', 'TELEGRAM_CHAT_ID': '123'}, {})
        self.assertNotIn('private', repr(configuration))
        with patch('maxtrade.notifications.requests.post', side_effect=requests.ConnectionError('123:private')):
            with self.assertRaises(ValueError) as error:
                send_message(configuration, 'Paper only')
        self.assertNotIn('private', str(error.exception))
        with self.assertRaises(ValueError):
            telegram_config({'TELEGRAM_CHAT_ID': '123'}, {})

    def test_daily_backup_can_restore_all_records(self):
        from datetime import datetime, timezone
        import sqlite3
        history = ScanHistory(self.path)
        history.save('Spot', '1h', 1, 'now', [])
        destination = history.daily_backup(datetime(2026, 10, 6, tzinfo=timezone.utc))
        restored = ScanHistory(destination)
        self.assertEqual(len(restored.recent()), 1)
        with sqlite3.connect(destination) as connection:
            self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_daily_reports_separate_net_win_rate_and_signal_accuracy(self):
        from datetime import datetime, timezone, timedelta
        from unittest.mock import Mock
        from maxtrade.notifications import save_daily_summary
        history = ScanHistory(self.path)
        ledger = Mock()
        ledger.performance.return_value = {'daily': [{'Date (UTC)': '2026-10-05', 'Closed': 2,
            'Wins': 1, 'Win rate %': 50.0, 'Net P&L (USDT)': -2.0}]}
        now = datetime(2026, 10, 6, tzinfo=timezone.utc)
        save_daily_summary(history, ledger, now)
        save_daily_summary(history, ledger, now)
        save_daily_summary(history, ledger, now + timedelta(days=1), days_ago=2)
        alerts = history.recent_alerts()
        self.assertEqual(len(alerts), 2)
        self.assertTrue(any('48h update' in row['message'] for row in alerts))
        self.assertIn('Net win rate: 50.00%', alerts[0]['message'])
        self.assertIn('Net P&L: -2.00 USDT', alerts[0]['message'])
        self.assertIn('Technical target accuracy: N/A', alerts[0]['message'])
