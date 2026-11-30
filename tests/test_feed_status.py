from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch

import requests

from maxtrade.coindcx import INTERVAL_MS
from maxtrade.feed_status import closed_candle, option_quote, probe_live_feeds, safe_error


class FeedStatusTests(unittest.TestCase):
    def test_deribit_does_not_report_empty_stale_or_invalid_quotes_as_live(self):
        client = MagicMock()
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        valid = {'instrument_name': 'BTC-NOV-100000-C', 'bid_price': 0.01, 'ask_price': 0.02,
                 'creation_timestamp': now - 1000}
        client.summaries.return_value = [dict(valid, creation_timestamp=now - 400000),
                                         dict(valid, ask_price='inf')]
        with self.assertRaises(ValueError):
            option_quote(client)
        client.summaries.return_value.append(valid)
        self.assertEqual(option_quote(client), datetime.fromtimestamp((now - 1000) / 1000, timezone.utc).isoformat())

    def test_partial_failure_does_not_hide_other_fresh_feeds(self):
        denied = requests.Response()
        denied.status_code = 403

        def read(_, lookup):
            if lookup is option_quote:
                raise requests.HTTPError('internal URL not for display', response=denied)
            return '2026-11-30T10:00:00+00:00'

        with patch('maxtrade.feed_status.capture', side_effect=read):
            rows = probe_live_feeds()
        self.assertEqual(len(rows), 9)
        self.assertEqual([row['Feed'] for row in rows[1:5]],
                         [f'CoinDCX futures · BTC {interval}' for interval in ('15m', '30m', '1h', '4h')])
        self.assertEqual(sum(row['Status'] == 'Fresh sample' for row in rows), 8)
        self.assertEqual(rows[5]['Detail'], 'HTTP 403 · request refused')
        self.assertNotIn('internal URL', str(rows))


    def test_shorter_futures_check_rejects_gaps_and_keeps_the_requested_interval(self):
        client = MagicMock()
        step = INTERVAL_MS['15m']
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        latest = (now // step - 1) * step
        bars = [{'time': latest - step * offset} for offset in range(61, -1, -1)]
        client.futures_candles.return_value = bars
        with patch('maxtrade.feed_status.market_evidence') as inspect:
            closed_candle(client, 'Futures', '15m')
            client.futures_candles.assert_called_once_with('B-BTC_USDT', '15m', count=80)
            self.assertEqual(len(inspect.call_args.args[0]), 60)
            self.assertEqual(inspect.call_args.args[3], '15m')
        client.futures_candles.return_value = bars[:45] + bars[46:]
        with self.assertRaises(ValueError) as error:
            closed_candle(client, 'Futures', '15m')
        self.assertEqual(safe_error(error.exception), 'Fewer than 60 contiguous closed candles')
