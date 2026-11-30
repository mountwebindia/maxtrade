"""One research-only BTC/ETH pass; schedule externally on durable infrastructure."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from maxtrade.adaptive_forecast import PAIRS, update_forecast
from maxtrade.coindcx import CoinDCXClient
from maxtrade.groq_ai import add_groq_review
from maxtrade.history import DEFAULT_PATH, ScanHistory
from maxtrade.notifications import deliver_notifications, save_setup_alert
from maxtrade.settings import TelegramConfig, telegram_config
from maxtrade.research import run_coordinated_research


def run(path: Path, notification: TelegramConfig | None = None) -> int:
    history = ScanHistory(path)
    failures = 0
    for symbol in PAIRS:
        client = CoinDCXClient()
        try:
            report = run_coordinated_research(client, 'Spot', symbol)
            update_forecast(path, client, report)
            if report.get('adaptive_forecast', {}).get('created'):
                add_groq_review(report)
            history.save_research(report)
            if notification is not None:
                save_setup_alert(history, report, datetime.now(timezone.utc))
            failed = not report.get('adaptive_forecast') or bool(report.get('forecast_scoring'))
            failures += int(failed)
            print(f'{datetime.now(timezone.utc).isoformat()} {symbol}: '
                  f'{"incomplete data" if failed else "shadow forecast tracked"}')
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, ArithmeticError):
            failures += 1
            print(f'{symbol}: research pass failed; no execution path')
        finally:
            client.session.close()
    if notification is not None:
        failures += deliver_notifications(history, notification, datetime.now(timezone.utc),
                                          research_setups_only=True)
    return failures


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DEFAULT_PATH)
    parser.add_argument('--telegram-research', action='store_true',
                        help='Send fresh spot setup alerts only, after verifying the private destination.')
    args = parser.parse_args()
    notification = None
    if args.telegram_research:
        try:
            notification = telegram_config()
        except ValueError:
            parser.error('Telegram configuration invalid; check private environment settings.')
        if notification is None:
            parser.error('Telegram configuration missing; confirm the private recipient first.')
    raise SystemExit(1 if run(args.database, notification) else 0)
