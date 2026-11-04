from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math

import requests

from maxtrade.accuracy import daily_accuracy
from maxtrade.settings import TelegramConfig, telegram_config


def crypto_signal_alert(product: str, interval: str, row: dict, now: datetime) -> dict | None:
    from maxtrade.coindcx import INTERVAL_MS
    if product not in {'Futures', 'Options'} or interval not in INTERVAL_MS or now.tzinfo is None:
        return None
    action = row.get('Signal')
    directions = {'LONG': 'LONG', 'SHORT': 'SHORT'} if product == 'Futures' else {'WATCH CALL': 'LONG', 'WATCH PUT': 'SHORT'}
    if action not in directions or (product == 'Options' and interval not in {'1h', '4h'}):
        return None
    try:
        now = now.astimezone(timezone.utc)
        duration = INTERVAL_MS[interval]
        candle_ms = int(row['Signal candle time'])
        closed = datetime.fromtimestamp((candle_ms + duration) / 1000, timezone.utc)
        expires = closed + timedelta(milliseconds=duration)
        if candle_ms % duration or not closed <= now < expires:
            return None
        symbol = row['Pair']
        direction = directions[action]
        prefix = 'Underlying ' if product == 'Options' else ''
        fields = ('entry', 'stop', 'target') if prefix else ('Entry', 'Stop', 'Target')
        entry, stop, target = [float(row[prefix + field]) for field in fields]
        if not all(math.isfinite(value) and value > 0 for value in (entry, stop, target)):
            return None
        if not (stop < entry < target if direction == 'LONG' else target < entry < stop):
            return None
        currency = None
        if product == 'Options':
            currency = row['Underlying currency']
            quote = datetime.fromisoformat(row['Quote UTC'])
            expiry = datetime.fromisoformat(row['Expiry UTC'])
            if (currency not in {'BTC', 'ETH'} or row.get('Source') != 'Deribit'
                    or not symbol.startswith(currency + '-') or row['Market'] != symbol
                    or row['Underlying trend'] != direction or action != 'WATCH ' + row['Type']
                    or quote.tzinfo is None or expiry.tzinfo is None
                    or not -30 <= (now - quote).total_seconds() < 300 or expiry <= now):
                return None
            bid, ask = float(row['Bid']), float(row['Ask'])
            if not all(math.isfinite(value) for value in (bid, ask)) or not 0 < bid <= ask:
                return None
            expires = min(expires, quote + timedelta(minutes=5), expiry).astimezone(timezone.utc)
            detail = (f"Deribit | {symbol} | Strike USD: {row['Strike USD']} | Expiry: {row['Expiry UTC']}\n"
                      f"Bid: {bid:.8g} | Ask: {ask:.8g} {currency} | Quote: {row['Quote UTC']}\n"
                      f'Underlying {direction} (USD): {entry:.8g} | SL: {stop:.8g} | TP: {target:.8g}\n'
                      'Abhi option kharidne/bechne ka signal nahi; premium entry/SL/TP available nahi.\n'
                      'Underlying levels option ke kharidne/bechne ke prices nahi hain.\n'
                      'WATCH only, not CALL/PUT buy approval.\n')
        else:
            if direction == 'LONG':
                steps = (f'Kharido (LONG entry): {entry:.8g}\n'
                         f'Profit book: {target:.8g} par bech kar close karo\n'
                         f'Stop-loss / SL: {stop:.8g} par bech kar close karo\n')
            else:
                steps = (f'Pehle becho (SHORT entry): {entry:.8g}\n'
                         f'Profit book: {target:.8g} par buy karke close karo\n'
                         f'Stop-loss / SL: {stop:.8g} par buy karke close karo\n')
            detail = (f'CoinDCX | {symbol}\n' + steps
                      + 'Ye signal ke reference prices hain, live fill ya profit guaranteed nahi.\n'
                      + 'Prices pair ki quote currency mein hain; entry miss ho to chase mat karo.\n')
        return {
            'fingerprint': 'crypto-signal-v1:' + json.dumps([product, symbol, interval, candle_ms, action]),
            'created_at': now.isoformat(), 'symbol': symbol, 'expires_at': expires.isoformat(),
            'message': (f'{action} | Crypto {product} | {interval} | Research only\n' + detail
                        + f"Reason: {str(row.get('Reason', 'Technical signal'))[:500]}\n"
                        + f'Closed candle: {closed.isoformat()}\nValid until: {expires.isoformat()}\n'
                        + 'Not PAPER approval or a real order.'),
            'stop': stop, 'target': target, 'candle_ms': candle_ms,
            'direction': direction, 'currency': currency,
        }
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return None


def save_setup_alert(history, report: dict, now: datetime) -> bool:
    direction = report.get('technical_bias')
    if direction not in {'LONG', 'SHORT'} or report.get('errors') or report.get('product') != 'Spot':
        return False
    hourly = next((item for item in report.get('evidence', []) if item.get('interval') == '1h'), None)
    if not hourly or hourly.get('completed') is not True or hourly.get('event_time_kind') != 'candle_close':
        return False
    try:
        closed = datetime.fromisoformat(hourly['event_time'])
        expires = datetime.fromisoformat(hourly['expires_at'])
        if closed.tzinfo is None or expires.tzinfo is None or now.tzinfo is None:
            return False
        if not closed <= now < min(expires, closed + timedelta(hours=1)):
            return False
        levels = [float(hourly['values'][field]) for field in ('entry', 'stop', 'target')]
        if not all(math.isfinite(value) and value > 0 for value in levels):
            return False
        entry, stop, target = levels
        if not (stop < entry < target if direction == 'LONG' else target < entry < stop):
            return False
        symbol = report['symbol']
        closed = closed.astimezone(timezone.utc)
        expires = min(expires, closed + timedelta(hours=1)).astimezone(timezone.utc)
        fingerprint = 'setup-v1:' + json.dumps([report['product'], symbol, direction, closed.isoformat()])
        blockers = '; '.join(dict.fromkeys(report.get('blockers', []))) or 'None recorded; not approval'
        quality = report.get('quality') or {}
        shadow = '; '.join(dict.fromkeys(quality.get('blockers', []))) or 'None recorded; not approval'
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    action = 'BUY' if direction == 'LONG' else 'SELL'
    message = (f'{action} setup | Spot | 1h | Research only\n'
               f'Reason: {hourly.get("reason") or "Decision evidence unavailable"}\n'
               f'Entry: {entry:.8g} | SL: {stop:.8g} | TP: {target:.8g}\n'
               f'Closed candle: {closed:%Y-%m-%d %H:%M} UTC\n'
               f'Valid until: {expires:%Y-%m-%d %H:%M} UTC | Not live\n'
               f'PAPER decision: {report.get("decision", "UNAVAILABLE")}\n'
               f'PAPER blockers: {blockers}\n'
               f'Shadow quality blockers: {shadow} | Shadow only\n'
               'Setup is not PAPER approval. Spot SELL is research only; no short order.')
    history.save_alert(fingerprint, now.astimezone(timezone.utc).isoformat(), symbol, message,
                       expires_at=expires.isoformat())
    return True


def send_message(configuration: TelegramConfig, message: str) -> None:
    try:
        response = requests.post(
            f'https://api.telegram.org/bot{configuration.token}/sendMessage',
            json={'chat_id': configuration.chat_id, 'text': message[:4000],
                  'link_preview_options': {'is_disabled': True}}, timeout=15, allow_redirects=False,
        )
        if response.status_code != 200 or response.json().get('ok') is not True:
            raise ValueError('Telegram rejected delivery; check bot access and chat ID privately.')
    except (requests.RequestException, TypeError, AttributeError, ValueError):
        raise ValueError('Telegram delivery failed; check configuration, bot access and network.') from None


def deliver_notifications(history, configuration: TelegramConfig, now: datetime) -> int:
    failures = 0
    for alert in history.claim_notifications(configuration.chat_id, now):
        if alert['fingerprint'].startswith('setup-v1:'):
            try:
                identity = json.loads(alert['fingerprint'][len('setup-v1:'):])
                closed = datetime.fromisoformat(identity[3])
                if closed.tzinfo is None or not closed <= now < closed + timedelta(hours=1):
                    continue
            except (ValueError, TypeError, IndexError, KeyError):
                continue
        error = None
        try:
            heading = 'MaxTrade | Research setup' if alert['fingerprint'].startswith(('setup-v1:', 'crypto-signal-v1:')) else 'MaxTrade | Sirf PAPER simulation'
            send_message(configuration, f"{heading}\n{alert['symbol']}\n{alert['created_at']}\n{alert['message']}\nReal order nahi bheja gaya.")
        except ValueError as failure:
            error = str(failure)
            failures += 1
        history.finish_notification(alert['id'], configuration.chat_id, now, error)
    return failures


def save_daily_summary(history, ledger, now: datetime, days_ago: int = 1) -> None:
    day = (now.astimezone(timezone.utc) - timedelta(days=days_ago)).date().isoformat()
    performance = ledger.performance()
    paper = next((row for row in performance['daily'] if row['Date (UTC)'] == day), None)
    predictions = history.predictions()
    phase = 'provisional' if days_ago == 1 else '48h update'
    message = f'Roz ka report {day} UTC | {phase}\n'
    if paper:
        message += f"Band trades: {paper['Closed']} | Jeete: {paper['Wins']} | Net win rate: {paper['Win rate %']:.2f}%\nNet P&L: {paper['Net P&L (USDT)']:.2f} USDT\n"
    else:
        message += 'Band paper trades: 0 | Net win rate: N/A\n'
    for product in ('Spot', 'Futures', 'Options'):
        accuracy = next((row for row in daily_accuracy([record for record in predictions if record['product'] == product])
                         if row['Date UTC'] == day), None)
        label = 'Options (underlying only, not premium P&L)' if product == 'Options' else product
        if accuracy:
            value = accuracy['Target accuracy %']
            rate = 'N/A' if value is None else f'{value:.2f}%'
            message += f"{label} | Technical target accuracy: {rate} | Check hue: {accuracy['Scored']} | Pending: {accuracy['Pending']} | Data gaps: {accuracy['Data gaps']}\n"
        else:
            message += f'{label} | Technical target accuracy: N/A | Check hue: 0\n'
    message += 'Pending aur data gaps count nahi hue; 24h outcomes baad mein resolve ho sakte hain. Signal accuracy ka matlab net profit nahi hai.'
    history.save_alert(f'daily-summary:{day}:{days_ago}', now.astimezone(timezone.utc).isoformat(), 'DAILY REPORT', message)


def deliver_dashboard_notifications(history) -> None:
    import sqlite3
    import streamlit as st
    try:
        try:
            secrets = st.secrets.to_dict()
        except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
            secrets = {}
        configuration = telegram_config(secrets=secrets)
        if configuration is None:
            st.caption('Telegram not configured; crypto signal alerts saved locally.')
        elif deliver_notifications(history, configuration, datetime.now(timezone.utc)):
            st.warning('Telegram delivery failed; unexpired alerts remain queued for retry.')
    except (ValueError, OSError, sqlite3.Error):
        st.warning('Telegram unavailable; saved signals retained. Check notification settings and database access.')


def render_telegram_settings() -> None:
    import sqlite3
    import streamlit as st
    from maxtrade.history import ScanHistory

    st.markdown('#### Telegram alerts')
    try:
        secrets = st.secrets.to_dict()
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        secrets = {}
    try:
        configuration = telegram_config(secrets=secrets)
    except ValueError as error:
        st.warning(str(error))
        configuration = None
    st.info('Configured · delivery unverified' if configuration else 'Not configured')
    if st.button('Test Telegram delivery', icon=':material/send:', disabled=configuration is None, key='telegram_test'):
        try:
            send_message(configuration, 'MaxTrade PAPER alerts connect ho gaye. Koi real order nahi bheja gaya.')
            st.success('Telegram test delivered.')
        except ValueError as error:
            st.warning(str(error))
    try:
        status = ScanHistory().notification_status()
    except (OSError, sqlite3.Error):
        st.warning('Notification history unavailable: database access failed. Stored alerts have not been replaced or reset.')
        return
    if status:
        st.dataframe(status, hide_index=True, width='stretch')