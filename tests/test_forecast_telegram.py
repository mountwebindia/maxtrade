import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from maxtrade.history import ScanHistory
from maxtrade.notifications import deliver_notifications
from maxtrade.settings import TelegramConfig


class ForecastTelegramTests(unittest.TestCase):
    @patch('maxtrade.notifications.send_message')
    def test_opt_in_dispatches_only_fresh_spot_setups_once(self, send):
        with TemporaryDirectory() as directory:
            history = ScanHistory(Path(directory) / 'forecast.sqlite')
            now = datetime(2026, 10, 4, 12, 15, tzinfo=timezone.utc)
            closed = now.replace(minute=0)
            for fingerprint, expiry, message in [
                ('setup-v1:' + json.dumps(['Spot', 'BTC', 'LONG', closed.isoformat()]),
                 now + timedelta(minutes=10), 'Fresh entry | SL | TP'),
                ('setup-v1:' + json.dumps(['Spot', 'BTC', 'LONG', (closed - timedelta(hours=1)).isoformat()]),
                 now - timedelta(minutes=1), 'Expired setup'),
                ('paper-position:1:OPEN', now + timedelta(minutes=10), 'Private paper position'),
                ('crypto-signal-v1:test', now + timedelta(minutes=10), 'Other scanner'),
            ]:
                history.save_alert(fingerprint, now.isoformat(), 'BTC', message, expiry.isoformat())
            config = TelegramConfig('test-token', '123')
            for _ in range(2):
                self.assertEqual(deliver_notifications(history, config, now, research_setups_only=True), 0)
            send.assert_called_once()
            self.assertIn('Fresh entry', send.call_args.args[1])
            self.assertNotIn('Private paper position', send.call_args.args[1])
            self.assertEqual(len(history.notification_status()), 1)
