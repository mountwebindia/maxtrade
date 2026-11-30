"""Authenticated, public data-feed diagnostics; never scans, trades or sends alerts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from math import isfinite

import requests

from maxtrade.coindcx import CoinDCXClient, INTERVAL_MS, normalize_candles
from maxtrade.options import DeribitClient
from maxtrade.research import fetch_sentiment, market_evidence
from maxtrade.research_sources import fetch_derivatives, fetch_news


class CandleCoverageError(ValueError):
    pass


class OptionQuoteCoverageError(ValueError):
    pass


def safe_error(error):
    if isinstance(error, OptionQuoteCoverageError):
        return 'No valid two-sided option quote in the last 5 minutes'
    if isinstance(error, CandleCoverageError):
        return 'Fewer than 60 contiguous closed candles'
    if isinstance(error, requests.HTTPError) and error.response is not None:
        code = error.response.status_code
        return f'HTTP {code}' + {403: ' · request refused', 429: ' · rate limit'}.get(code, '')
    if isinstance(error, requests.Timeout):
        return 'Provider timed out'
    if isinstance(error, requests.RequestException):
        return 'Network or response unavailable'
    return 'Missing, stale or invalid provider data'


def capture(client_class, lookup):
    client = client_class()
    try:
        return lookup(client)
    finally:
        client.session.close()


def closed_candle(client, product, interval='1h'):
    method = client.spot_candles if product == 'Spot' else client.futures_candles
    bars = method('B-BTC_USDT', interval, count=80)
    now = datetime.now(timezone.utc)
    closed = normalize_candles(bars, interval, count=60, now_ms=int(now.timestamp() * 1000))
    duration = INTERVAL_MS[interval]
    if len(closed) < 60 or any(
        int(future['time']) - int(prior['time']) != duration for prior, future in zip(closed, closed[1:])
    ):
        raise CandleCoverageError()
    evidence = market_evidence(closed, product, 'B-BTC_USDT', interval, now)
    return evidence.event_time


def option_quote(client):
    # Book summaries avoid collecting authenticated account data or submitting a scan.
    rows = client.summaries('BTC')
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    fresh = []
    for item in rows:
        try:
            stamp = int(item['creation_timestamp'])
            bid, ask = float(item['bid_price']), float(item['ask_price'])
            if (item['instrument_name'].startswith('BTC-')
                    and isfinite(bid) and isfinite(ask) and 0 < bid <= ask
                    and -30_000 <= now_ms - stamp <= 300_000):
                fresh.append(stamp)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    if not fresh:
        raise OptionQuoteCoverageError()
    return datetime.fromtimestamp(max(fresh) / 1000, timezone.utc).isoformat()


def probe_live_feeds():
    probes = [
        ('CoinDCX spot · BTC 1h', CoinDCXClient, lambda c: closed_candle(c, 'Spot')),
        *((f'CoinDCX futures · BTC {interval}', CoinDCXClient,
           lambda c, interval=interval: closed_candle(c, 'Futures', interval))
          for interval in ('15m', '30m', '1h', '4h')),
        ('Deribit BTC options', DeribitClient, option_quote),
        ('Deribit BTC perpetual', CoinDCXClient, lambda c: fetch_derivatives(c.session, 'B-BTC_USDT')['event_time']),
        ('CoinDesk headlines', CoinDCXClient, lambda c: max(x['event_time'] for x in fetch_news(c.session)['items'])),
        ('Fear & Greed', CoinDCXClient, lambda c: fetch_sentiment(c.session)['event_time']),
    ]

    def check(probe):
        name, client_class, lookup = probe
        try:
            data_at = capture(client_class, lookup)
            return {'Feed': name, 'Status': 'Fresh sample', 'Data time (UTC)': data_at, 'Detail': ''}
        except (requests.RequestException, KeyError, TypeError, ValueError, ArithmeticError, OSError) as error:
            return {'Feed': name, 'Status': 'Unavailable', 'Data time (UTC)': '', 'Detail': safe_error(error)}

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(check, probes))


def render_feed_status():
    import streamlit as st

    st.caption('Checks public provider data from this host. Does not send Telegram alerts or submit any order.')
    if st.button('Check live feeds', key='probe_live_feeds'):
        with st.spinner('Checking price, derivatives, news and sentiment feeds...'):
            rows = probe_live_feeds()
            st.session_state['live_feed_status'] = (datetime.now(timezone.utc).isoformat(), rows)
    saved = st.session_state.get('live_feed_status')
    if saved:
        st.caption(f'Checked {saved[0]}. A successful sample is not continuous uptime.')
        for row in saved[1]:
            if row['Status'] == 'Unavailable':
                st.warning(f"{row['Feed']}: {row['Detail']}")
        st.dataframe(saved[1], hide_index=True, width='stretch')
