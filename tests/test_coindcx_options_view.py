from datetime import datetime, timezone
from unittest import TestCase

from maxtrade.coindcx_options_view import COLUMNS, parse_observed_at, parse_snapshot


class CoinDCXOptionsSnapshotTests(TestCase):
    def parse(self, *rows):
        return parse_snapshot(",".join(COLUMNS) + "\n" + "\n".join(rows))

    def test_valid_rows_normalize_side_sort_and_keep_bid_ask(self):
        rows = self.parse("2026-12-11,1725,p,12,13,12.5,12.2,50.5,100,500",
                          "2026-12-04,1700,C,,10,9,,,,")
        self.assertEqual([row["side"] for row in rows], ["CALL", "PUT"])
        self.assertEqual(rows[0]["bid"], "—")
        self.assertEqual((rows[1]["bid"], rows[1]["ask"], rows[1]["mark"]), ("12", "13", "12.5"))

    def test_bad_quotes_and_duplicate_contracts_are_rejected(self):
        for row in ("2026-12-11,1725,P,13,12,12.5,12.2,50.5,100,500",
                    "2026-12-32,1725,P,12,13,12.5,12.2,50.5,100,500",
                    "2026-12-11,=CMD,P,12,13,12.5,12.2,50.5,100,500",
                    "2026-12-11,1725,P,Infinity,13,12.5,12.2,50.5,100,500"):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.parse(row)
        with self.assertRaises(ValueError):
            self.parse("2026-12-11,1725,P,12,13,12.5,12.2,50.5,100,500",
                       "2026-12-11,1725.0,PUT,12,13,12.5,12.2,50.5,100,500")

    def test_timestamp_is_timezone_aware_and_not_future(self):
        now = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)
        self.assertEqual(parse_observed_at("2026-12-02T08:25:00+05:30", now).hour, 2)
        for value in ("2026-12-02T08:25:00", "2026-12-02T08:31:00+05:30"):
            with self.assertRaises(ValueError):
                parse_observed_at(value, now)
