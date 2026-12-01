from decimal import Decimal
import hashlib
import hmac
import json
import unittest
from unittest.mock import Mock, patch

import requests

from maxtrade.coindcx_balance import BalanceLookupError, fetch_balances


class CoinDCXBalanceTests(unittest.TestCase):
    @patch("maxtrade.coindcx_balance.requests.post")
    def test_one_signed_read_only_request(self, post):
        post.return_value = Mock(status_code=200, **{"json.return_value": [
            {"currency": "eth", "balance": Decimal("1.00000001"), "locked_balance": "0.2"},
            {"currency": "INR", "balance": 0, "locked_balance": 0},
        ]})
        self.assertEqual(fetch_balances("demo-key", "demo-secret"), [
            {"Currency": "ETH", "Balance": "1.00000001", "Locked": "0.2"},
        ])
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args, ("https://api.coindcx.com/exchange/v1/users/balances",))
        self.assertEqual(set(json.loads(kwargs["data"])), {"timestamp"})
        self.assertIsInstance(json.loads(kwargs["data"])["timestamp"], int)
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["headers"]["X-AUTH-APIKEY"], "demo-key")
        self.assertNotIn(b"demo-secret", kwargs["data"])
        self.assertNotIn("demo-secret", repr(kwargs["headers"]))
        self.assertEqual(kwargs["headers"]["X-AUTH-SIGNATURE"],
                         hmac.new(b"demo-secret", kwargs["data"], hashlib.sha256).hexdigest())

    @patch("maxtrade.coindcx_balance.requests.post")
    def test_empty_or_invalid_credentials_never_send_a_request(self, post):
        for key, secret in (("", "s"), ("k", ""), ("k\r\nz", "s")):
            with self.subTest(key=key), self.assertRaises(BalanceLookupError):
                fetch_balances(key, secret)
        post.assert_not_called()

    @patch("maxtrade.coindcx_balance.requests.post")
    def test_provider_errors_are_sanitized_and_not_retried(self, post):
        post.return_value = Mock(status_code=403, text="demo-secret")
        with self.assertRaisesRegex(BalanceLookupError, "allowed server IP") as error:
            fetch_balances("demo-key", "demo-secret")
        self.assertNotIn("demo-secret", str(error.exception))
        post.assert_called_once()
        post.return_value.json.assert_not_called()

    @patch("maxtrade.coindcx_balance.requests.post")
    def test_transport_error_does_not_leak_raw_exception(self, post):
        post.side_effect = requests.Timeout("demo-secret")
        with self.assertRaisesRegex(BalanceLookupError, "could not be reached") as error:
            fetch_balances("demo-key", "demo-secret")
        self.assertNotIn("demo-secret", str(error.exception))
        post.assert_called_once()

    @patch("maxtrade.coindcx_balance.requests.post")
    def test_invalid_balance_schema_does_not_render(self, post):
        post.return_value = Mock(status_code=200, **{"json.return_value": [
            {"currency": "ETH", "balance": "NaN", "locked_balance": "0"},
        ]})
        with self.assertRaisesRegex(BalanceLookupError, "unrecognized balance response"):
            fetch_balances("demo-key", "demo-secret")
