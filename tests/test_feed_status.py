from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch

import requests

from maxtrade.feed_status import option_quote, probe_live_feeds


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
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(row['Status'] == 'Fresh sample' for row in rows), 5)
        self.assertEqual(rows[2]['Detail'], 'HTTP 403 · request refused')
        self.assertNotIn('internal URL', str(rows))
