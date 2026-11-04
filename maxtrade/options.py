from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from time import time
from typing import Any, Callable

import requests
from blackscholes import BlackScholesCall, BlackScholesPut

from maxtrade.coindcx import INTERVAL_MS, aggregate_candles, aggregate_four_hour_candles, normalize_candles
from maxtrade.signals import analyze_candles


def finite_number(value: Any) -> float:
    number = float(value)
    if not isfinite(number):
        raise ValueError("Non-finite options market data")
    return number


class DeribitClient:
    def __init__(self) -> None:
        self.session = requests.Session()

    def _get(self, method: str, **params: Any) -> Any:
        response = self.session.get(
            f"https://www.deribit.com/api/v2/public/{method}", params=params, timeout=12
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or "error" in payload or "result" not in payload:
            raise ValueError("Deribit returned an invalid response or API error")
        return payload["result"]

    def instruments(self, currency: str) -> list[dict[str, Any]]:
        result = self._get("get_instruments", currency=currency, kind="option", expired="false")
        if not isinstance(result, list):
            raise ValueError("Invalid options instrument list")
        return result

    def summaries(self, currency: str) -> list[dict[str, Any]]:
        result = self._get("get_book_summary_by_currency", currency=currency, kind="option")
        if not isinstance(result, list):
            raise ValueError("Invalid options summary list")
        return result

    def ticker(self, instrument: str) -> dict[str, Any]:
        result = self._get("ticker", instrument_name=instrument)
        if not isinstance(result, dict) or result.get("instrument_name") != instrument:
            raise ValueError("Invalid or mismatched options ticker")
        return result

    def underlying_candles(self, currency: str, interval: str,
                           include_open: bool = False, count: int = 130) -> list[dict[str, Any]]:
        now_ms = int(time() * 1000)
        if interval in ('2m', '3m', '45m', '120m', '180m'):
            source = next(value for value in ('1h', '15m', '5m', '1m')
                          if INTERVAL_MS[interval] % INTERVAL_MS[value] == 0)
            ratio = INTERVAL_MS[interval] // INTERVAL_MS[source]
            candles = self.underlying_candles(currency, source, include_open, count=min(120 * ratio + ratio, 500))
            bars = aggregate_candles(candles, source, interval, now_ms if include_open else None)
            return normalize_candles(bars, interval, now_ms=now_ms, include_open=include_open)
        count = 500 if interval == "4h" else count
        source_interval = "1h" if interval == "4h" else interval
        resolution = "1D" if source_interval == "1d" else str(INTERVAL_MS[source_interval] // 60_000)
        payload = self._get(
            "get_tradingview_chart_data", instrument_name=f"{currency}-PERPETUAL",
            resolution=resolution, start_timestamp=now_ms - count * INTERVAL_MS[source_interval], end_timestamp=now_ms,
        )
        fields = ["ticks", "open", "high", "low", "close", "volume"]
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise ValueError("Underlying candle history unavailable")
        arrays = [payload.get(field) for field in fields]
        if not all(isinstance(values, list) for values in arrays) or len({len(values) for values in arrays}) != 1:
            raise ValueError("Invalid underlying candle arrays")
        candles = [dict(zip(["time", *fields[1:]], values)) for values in zip(*arrays)]
        hourly = normalize_candles(candles, source_interval, count=count, now_ms=now_ms, include_open=include_open)
        if interval == "4h":
            return normalize_candles(aggregate_four_hour_candles(hourly, now_ms=now_ms if include_open else None),
                                     "4h", now_ms=now_ms, include_open=include_open)
        return hourly


def option_chain(client: DeribitClient, currency: str, now_ms: int | None = None) -> list[dict[str, Any]]:
    if currency not in {'BTC', 'ETH'}:
        raise ValueError('Only BTC and ETH option chains are supported')
    now_ms = int(time() * 1000) if now_ms is None else now_ms
    instruments = {item['instrument_name']: item for item in client.instruments(currency)
                   if item.get('is_active') is True and item.get('state') == 'open'
                   and item.get('kind') == 'option' and item.get('base_currency') == currency
                   and item.get('quote_currency') == currency
                   and item.get('option_type') in {'call', 'put'}
                   and finite_number(item['expiration_timestamp']) > now_ms}
    rows = {}
    for quote in client.summaries(currency):
        instrument = instruments.get(quote.get('instrument_name'))
        if not instrument:
            continue
        expiry = datetime.fromtimestamp(instrument['expiration_timestamp'] / 1000, timezone.utc).isoformat()
        strike = finite_number(instrument['strike'])
        if strike <= 0:
            raise ValueError('Invalid option strike')
        row = rows.setdefault((expiry, strike), {'Expiry UTC': expiry, 'Strike USD': strike})
        side = instrument['option_type'].upper()
        row[f'{side} contract'] = instrument['instrument_name']
        age = now_ms - finite_number(quote['creation_timestamp'])
        row[f'{side} quote status'] = 'CURRENT' if -30000 <= age <= 300000 else 'STALE'
        row[f'{side} quote UTC'] = datetime.fromtimestamp(quote['creation_timestamp'] / 1000, timezone.utc).isoformat()
        for field, title in [('bid_price', 'bid'), ('ask_price', 'ask'), ('mark_price', 'mark'),
                             ('mark_iv', 'IV %'), ('open_interest', 'OI'), ('volume', 'volume')]:
            value = quote.get(field)
            number = finite_number(value) if value is not None else None
            if number is not None and number < 0:
                raise ValueError('Invalid negative option quote')
            row[f'{side} {title}'] = number if -30000 <= age <= 300000 else None
    if not rows:
        raise ValueError('No active option chain quotes available')
    return [rows[key] for key in sorted(rows)]


class StaleOpenInterest(ValueError):
    pass


def current_oi_quotes(rows: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    current = []
    for original in rows:
        row = dict(original)
        for side in ('CALL', 'PUT'):
            try:
                quoted = datetime.fromisoformat(str(row[f'{side} quote UTC']).replace('Z', '+00:00'))
                value = finite_number(row[f'{side} OI'])
                if quoted.tzinfo is None or not -30 <= (now - quoted).total_seconds() <= 300 or value < 0:
                    raise ValueError('Invalid OI quote')
                row[f'{side} OI'] = value
            except (KeyError, TypeError, ValueError, OverflowError):
                row[f'{side} OI'] = None
        current.append(row)
    return current


def futures_oi_history(currency: str, period: str = '1h') -> list[dict[str, Any]]:
    if currency not in {'BTC', 'ETH'} or period not in {'5m', '15m', '1h', '4h', '1d'}:
        raise ValueError('Unsupported futures OI market or period')
    response = requests.get('https://fapi.binance.com/futures/data/openInterestHist',
                            params={'symbol': f'{currency}USDT', 'period': period, 'limit': 100}, timeout=12)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or not payload or len(payload) > 100:
        raise ValueError('Futures OI history unavailable')
    rows = []
    now_ms = int(time() * 1000)
    for item in payload:
        if not isinstance(item, dict) or item.get('symbol') != f'{currency}USDT':
            raise ValueError('Mismatched futures OI market')
        timestamp = finite_number(item['timestamp'])
        quantity = finite_number(item['sumOpenInterest'])
        notional = finite_number(item['sumOpenInterestValue'])
        if timestamp <= 0 or timestamp > now_ms + 30000 or quantity < 0 or notional < 0:
            raise ValueError('Invalid futures OI history')
        if rows and timestamp <= rows[-1]['timestamp']:
            raise ValueError('Unordered futures OI history')
        rows.append({'timestamp': timestamp, 'quantity': quantity, 'notional': notional})
    if now_ms - rows[-1]['timestamp'] > 2 * INTERVAL_MS[period]:
        raise StaleOpenInterest('Stale futures OI history')
    return rows


def render_oi_profiles(currency: str, product: str) -> None:
    import pandas as pd
    import plotly.graph_objects as go
    import streamlit as st

    @st.cache_data(ttl=60, show_spinner=False)
    def load_chain(market: str):
        client = DeribitClient()
        try:
            return option_chain(client, market), datetime.now(timezone.utc).isoformat()
        finally:
            client.session.close()

    @st.cache_data(ttl=60, show_spinner=False)
    def load_history(market: str, period: str):
        return futures_oi_history(market, period), datetime.now(timezone.utc).isoformat()

    st.subheader('Open interest')
    if currency not in {'BTC', 'ETH'}:
        st.info('OI profiles unavailable for this market. Supported markets: BTC and ETH.')
        return
    views = ['Options by strike', 'Futures over time']
    view = st.segmented_control('OI view', views, default=views[0] if product == 'Options' else views[1],
                                key=f'chart_oi_view_{product}')
    if view is None:
        return
    st.caption(f'Deribit options · OI in {currency} · missing or stale quotes omitted' if view == views[0] else
               f'Binance {currency}USDT USD-M futures · not CoinDCX OI · latest 100 samples, up to 30 days')
    if st.button('Refresh OI', icon=':material/refresh:', key='chart_oi_refresh'):
        load_chain.clear()
        load_history.clear()
        st.rerun()
    try:
        if view == views[0]:
            rows, fetched = load_chain(currency)
            expiries = sorted({row['Expiry UTC'] for row in rows})
            expiry = st.selectbox('OI expiry (UTC)', expiries, key=f'chart_oi_expiry_{currency}')
            selected = [row for row in rows if row['Expiry UTC'] == expiry]
            current = current_oi_quotes(selected, datetime.now(timezone.utc))
            frame = pd.DataFrame(current)
            figure = go.Figure()
            available = False
            for side, color in [('CALL', '#00b890'), ('PUT', '#f45164')]:
                values = frame.get(f'{side} OI', pd.Series(index=frame.index, dtype=float))
                available = available or bool(values.notna().any())
                figure.add_bar(x=values, y=frame['Strike USD'], orientation='h', name=side,
                               marker_color=color, hovertemplate=f'{side} OI: %{{x}} {currency}<br>Strike: $%{{y}}<extra></extra>')
            if not available:
                st.warning('No current OI quotes for this expiry. Quotes must be within 5 minutes; missing or expired quotes are not plotted.')
                return
            figure.update_layout(barmode='group', xaxis_title=f'OI ({currency})', yaxis_title='Strike (USD)',
                                 yaxis_type='category')
            timestamps = [datetime.fromisoformat(row[f'{side} quote UTC'].replace('Z', '+00:00')).astimezone(timezone.utc)
                          for row in current for side in ('CALL', 'PUT') if row[f'{side} OI'] is not None]
            omitted = sum(row[f'{side} OI'] is None for row in current for side in ('CALL', 'PUT'))
            data_status = (f'Quote times {min(timestamps):%d %b %Y %H:%M:%S} to '
                           f'{max(timestamps):%d %b %Y %H:%M:%S} UTC · '
                           f'{len(timestamps)} current / {omitted} missing or expired · 5-minute freshness limit')
        else:
            period = st.selectbox('OI period', ['5m', '15m', '1h', '4h', '1d'], index=2, key='chart_oi_period')
            rows, fetched = load_history(currency, period)
            now_ms = datetime.now(timezone.utc).timestamp() * 1000
            if not -30000 <= now_ms - rows[-1]['timestamp'] <= 2 * INTERVAL_MS[period]:
                raise StaleOpenInterest('Stale cached futures OI history')
            frame = pd.DataFrame(rows)
            unit = st.radio('OI units', ['Base currency', 'Notional USDT'], horizontal=True, key='chart_oi_units')
            quantity = unit == 'Base currency'
            figure = go.Figure(go.Scatter(x=pd.to_datetime(frame['timestamp'], unit='ms', utc=True),
                                         y=frame['quantity' if quantity else 'notional'], mode='lines',
                                         name='Open interest', connectgaps=False, line_color='#327ba5'))
            figure.update_layout(xaxis_title='UTC', yaxis_title=f'OI ({currency if quantity else "USDT"})')
            latest = datetime.fromtimestamp(rows[-1]['timestamp'] / 1000, timezone.utc)
            data_status = (f'Latest sample {latest:%d %b %Y %H:%M:%S} UTC · '
                           f'{max(0, int((now_ms - rows[-1]["timestamp"]) / 60000))} min old · '
                           f'Freshness limit: 2 × {period}')
        figure.update_layout(height=400, margin={'l': 10, 'r': 10, 't': 45, 'b': 45},
                     legend={'orientation': 'h', 'y': 1.12, 'yanchor': 'bottom'},
                     uirevision=f'{currency}-{view}')
        st.plotly_chart(figure, width='stretch', key='chart_oi_plot')
        st.caption(data_status)
        st.caption(f'Fetched {fetched} · cache 60 seconds · snapshot, not streaming')
    except StaleOpenInterest:
        st.warning('OI data is stale; expired samples are not plotted. Price candles are unaffected.')
    except requests.Timeout:
        st.warning('OI provider timed out. Price candles are unaffected.')
    except requests.HTTPError as error:
        reason = 'rate limited' if error.response is not None and error.response.status_code == 429 else 'unavailable'
        st.warning(f'OI provider {reason}. Price candles are unaffected.')
    except (requests.RequestException, KeyError, TypeError, ValueError, OverflowError, OSError):
        st.warning('OI unavailable or invalid from the selected provider. Price candles are unaffected.')


def render_option_selection(currency: str, key: str) -> tuple[int, int | None]:
    import streamlit as st

    labels = {3: '3 days', 7: '1 week (7 days)', 10: '10 days', 15: '15 days'}
    minimum_days = st.selectbox('Minimum days to expiry', list(labels), format_func=labels.get,
                                key=f'{key}_minimum_days')
    snapshot_key = f'{key}_chain_snapshot'
    refresh = st.button('Refresh option chain', icon=':material/refresh:', key=f'{key}_chain_load', width='stretch')
    snapshot = st.session_state.get(snapshot_key)
    now = datetime.now(timezone.utc)
    age = (now - datetime.fromisoformat(snapshot['fetched'])).total_seconds() if snapshot else 60
    if refresh or not snapshot or snapshot['currency'] != currency or not 0 <= age < 60:
        st.session_state.pop(snapshot_key, None)
        client = DeribitClient()
        try:
            with st.spinner('Loading CALL and PUT quotes...'):
                rows = option_chain(client, currency)
            st.session_state[snapshot_key] = {'currency': currency, 'rows': rows,
                                             'fetched': datetime.now(timezone.utc).isoformat()}
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            st.warning(f'Option chain unavailable: {error}')
        finally:
            client.session.close()
    snapshot = st.session_state.get(snapshot_key)
    if not snapshot or snapshot['currency'] != currency:
        return minimum_days, None
    expiries = sorted({row['Expiry UTC'] for row in snapshot['rows']
                       if minimum_days * 86400 <= (datetime.fromisoformat(row['Expiry UTC']) - now).total_seconds() <= 45 * 86400})
    if not expiries:
        st.info(f'No available {currency} expiries between {minimum_days} and 45 days.')
        return minimum_days, None
    expiry_key = f'{key}_chain_expiry'
    if st.session_state.get(expiry_key) not in expiries:
        st.session_state[expiry_key] = expiries[0]
    expiry = st.selectbox('Expiry date (UTC)', expiries,
                         format_func=lambda value: datetime.fromisoformat(value).strftime('%d %b %Y · %H:%M UTC'),
                         key=expiry_key)
    return minimum_days, int(datetime.fromisoformat(expiry).timestamp() * 1000)


def render_option_chain(currency: str, key: str, selection: tuple[int, int | None] | None = None) -> None:
    import pandas as pd
    import streamlit as st

    st.subheader(f'{currency} option chain')
    st.caption(f'Deribit public quotes · premiums in {currency} · strike in USD · CoinDCX options API not connected')
    minimum_days, expiry_ms = render_option_selection(currency, key) if selection is None else selection
    snapshot = st.session_state.get(f'{key}_chain_snapshot')
    if expiry_ms is None or not snapshot or snapshot['currency'] != currency:
        return
    expiry = st.session_state[f'{key}_chain_expiry']
    rows = [row for row in snapshot['rows'] if row['Expiry UTC'] == expiry]
    scan_rows = (st.session_state.get('scan_results', [])
                 if key == 'signals' and st.session_state.get('scan_product') == 'Options'
                 and st.session_state.get('scan_currency') == currency
                 else st.session_state.get('chart_snapshot', {}).get('contracts', []) if key == 'chart' else [])
    saved_selection = (st.session_state.get('scan_option_settings') if key == 'signals' else
                       st.session_state.get('chart_snapshot', {}).get('option_settings'))
    if saved_selection is not None and saved_selection != (minimum_days, expiry_ms):
        scan_rows = []
    signals = {row['Market']: row for row in scan_rows if row.get('Source') == 'Deribit'}
    now = datetime.now(timezone.utc)
    def fresh(value: str | None, maximum_age: int) -> bool:
        try:
            age = (now - datetime.fromisoformat(value)).total_seconds()
            return -30 <= age <= maximum_age
        except (TypeError, ValueError):
            return False

    annotated = []
    for original in rows:
        row = dict(original)
        for side in ('CALL', 'PUT'):
            signal = signals.get(row.get(f'{side} contract'))
            current = (row.get(f'{side} quote status') == 'CURRENT'
                       and fresh(snapshot['fetched'], 60)
                       and fresh(row.get(f'{side} quote UTC'), 300)
                       and datetime.fromisoformat(expiry) > now)
            if signal and not fresh(signal.get('Quote UTC'), 300):
                signal = None
            if signal and signal.get('Signal') in {'CALL BUY', 'PUT BUY'}:
                from maxtrade.notifications import crypto_signal_alert
                interval = (st.session_state.get('scan_interval', '1h') if key == 'signals' else
                            st.session_state.get('chart_snapshot', {}).get('selection', ('Options', '1h', currency))[1])
                if crypto_signal_alert('Options', interval, signal, now) is None:
                    signal = None
            if not current and row.get(f'{side} quote status') == 'CURRENT':
                row[f'{side} quote status'] = 'STALE'
            row[f'{side} signal'] = signal.get('Signal', 'NOT SCANNED') if signal and current else 'NOT SCANNED' if current else 'UNAVAILABLE'
            row[f'{side} comment'] = (signal.get('Reason', '') if signal and current else
                                      'Run a contract scan; buy approval nahi.' if current else 'Quote stale ya unavailable; entry nahi.')
            row[f'{side} premium levels'] = 'N/A: premium entry/TP/SL strategy not available'
            if signal and current and signal.get('Signal') in {'CALL BUY', 'PUT BUY'}:
                row[f'{side} premium levels'] = (
                    f"BUY {signal['Entry']:.8g} / SL {signal['Stop']:.8g} / TP {signal['Target']:.8g} {currency}; "
                    f"rank {signal.get('Premium rank', 'N/A')}, modeled net {signal['Modeled net return %']:.2f}%")
        annotated.append(row)
    rows = annotated
    strikes = sorted({row['Strike USD'] for row in rows})
    range_key = f'{key}_chain_strikes'
    selection = (currency, expiry, tuple(strikes))
    if st.session_state.get(f'{key}_chain_selection') != selection:
        st.session_state.pop(range_key, None)
        st.session_state[f'{key}_chain_selection'] = selection
    if len(strikes) > 1:
        lower, upper = st.select_slider('Strike range (USD)', options=strikes,
                                       value=(strikes[0], strikes[-1]), key=range_key)
        rows = [row for row in rows if lower <= row['Strike USD'] <= upper]
    metrics = st.columns(3)
    metrics[0].metric('Strikes', len(rows))
    metrics[1].metric('CALL contracts', sum(bool(row.get('CALL contract')) for row in rows))
    metrics[2].metric('PUT contracts', sum(bool(row.get('PUT contract')) for row in rows))
    columns = ['CALL signal', 'CALL comment', 'CALL premium levels', 'CALL quote status', 'CALL volume', 'CALL OI', 'CALL IV %', 'CALL bid', 'CALL mark', 'CALL ask',
               'Strike USD', 'PUT bid', 'PUT mark', 'PUT ask', 'PUT IV %', 'PUT OI', 'PUT volume', 'PUT quote status', 'PUT signal', 'PUT comment', 'PUT premium levels']
    table = pd.DataFrame(rows).reindex(columns=columns).sort_values('Strike USD')
    styled = table.style.set_properties(subset=['Strike USD'], **{'font-weight': 'bold', 'background-color': '#263238', 'color': '#ffffff'})
    st.dataframe(styled, hide_index=True, width='stretch', height=480,
                 column_config={column: st.column_config.NumberColumn(format='%.6f')
                                for column in columns if column.endswith((' bid', ' ask', ' mark'))})
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(snapshot['fetched'])).total_seconds()
    if age > 60:
        st.warning('Option chain snapshot is older than one minute; refresh quotes.')
    st.caption(f"Fetched {snapshot['fetched']} · stale provider quotes are blank · OI/volume in base currency · not executable prices")
    st.download_button('Option chain CSV', pd.DataFrame(rows).to_csv(index=False),
                       file_name=f'{currency.lower()}-option-chain.csv', mime='text/csv',
                       icon=':material/download:', key=f'{key}_chain_csv')


def premium_plan(row: dict[str, Any]) -> dict[str, Any] | None:
    try:
        quoted = datetime.fromisoformat(row['Quote UTC'])
        expiry = datetime.fromisoformat(row['Expiry UTC'])
        if quoted.tzinfo is None or expiry.tzinfo is None:
            return None
        days = (expiry - quoted).total_seconds() / 86400
        spot, strike, iv, bid, ask, stop_spot, target_spot = [finite_number(row[field]) for field in (
            'Underlying price USD', 'Strike USD', 'IV %', 'Bid', 'Ask', 'Underlying stop', 'Underlying target')]
        if (not 3 <= days <= 45 or min(spot, strike, iv, bid, ask, stop_spot, target_spot) <= 0
                or bid > ask or row['Type'] not in {'CALL', 'PUT'}):
            return None
        is_call = row['Type'] == 'CALL'
        if not (stop_spot < spot < target_spot if is_call else target_spot < spot < stop_spot):
            return None
        pricing = BlackScholesCall if is_call else BlackScholesPut
        reference = pricing(S=spot, K=strike, T=days / 365, r=0, sigma=iv / 100).price() / spot
        if reference <= 0:
            return None
        levels = [bid * pricing(S=level, K=strike, T=(days - 1) / 365,
                                r=0, sigma=iv * .9 / 100).price() / level / reference
                  for level in (stop_spot, target_spot)]
        stop, target = levels
        if not all(isfinite(level) for level in levels) or not 0 < stop < bid <= ask < target:
            return None
        def net_exit(premium: float) -> float:
            fill = premium * .98
            return fill - min(.0003, fill * .125)
        cost = ask + min(.0003, ask * .125)
        profit, risk = net_exit(target) - cost, cost - net_exit(stop)
        if profit <= 0 or risk <= 0 or profit / risk < 1.5:
            return None
        return {'Entry': ask, 'Stop': stop, 'Target': target,
                'Premium model': 'BS-24h-IV90-v1', 'Model horizon hours': 24,
                'Modeled net return %': profit / cost * 100,
                'Modeled loss %': risk / cost * 100, 'Modeled net R:R': profit / risk}
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return None


def scan_options(client: DeribitClient, currency: str, interval: str, limit: int,
                 progress: Callable[[int, int, str], None] | None = None,
                 now_ms: int | None = None, minimum_days: int = 3,
                 expiry_ms: int | None = None) -> list[dict[str, Any]]:
    if currency not in {"BTC", "ETH"} or interval not in {"1h", "4h"} or not 1 <= limit <= 30:
        raise ValueError("Unsupported options scan settings")
    if minimum_days not in {3, 7, 10, 15}:
        raise ValueError("Minimum expiry must be 3, 7, 10 or 15 days")
    supplied_time = now_ms
    now_ms = int(time() * 1000) if now_ms is None else now_ms
    instruments = {}
    for instrument in client.instruments(currency):
        days = (finite_number(instrument["expiration_timestamp"]) - now_ms) / 86400000
        if (instrument.get("is_active") is True and instrument.get("state") == "open"
                and instrument.get("kind") == "option" and instrument.get("base_currency") == currency
                and instrument.get("quote_currency") == currency
                and instrument.get("option_type") in {"call", "put"} and minimum_days <= days <= 45
                and (expiry_ms is None or instrument['expiration_timestamp'] == expiry_ms)):
            instruments[instrument["instrument_name"]] = instrument
    summaries = {row["instrument_name"]: row for row in client.summaries(currency)
                 if row.get("instrument_name") in instruments}
    selected = sorted(summaries, key=lambda name: finite_number(summaries[name].get("volume_usd", 0)), reverse=True)[:limit]
    if not selected:
        raise ValueError(f"No open {minimum_days}-45 day options contracts matched the selected expiry")
    candles = client.underlying_candles(currency, interval)
    trend = analyze_candles(candles, allow_short=True)
    results = []
    for name in selected:
        instrument = instruments[name]
        row = {
            "Market": name, "Pair": name, "Source": "Deribit", "Premium currency": currency,
            "Signal candle time": int(candles[-1]['time']), "Underlying currency": currency,
            "Underlying entry": trend.entry, "Underlying stop": trend.stop,
            "Underlying target": trend.target,
            "Type": instrument["option_type"].upper(), "Strike USD": finite_number(instrument["strike"]),
            "Expiry UTC": datetime.fromtimestamp(instrument["expiration_timestamp"] / 1000, timezone.utc).isoformat(),
            "Days to expiry": round((instrument["expiration_timestamp"] - now_ms) / 86400000, 2),
            "Minimum expiry days": minimum_days,
            "Signal": "DATA ERROR", "Price": None, "Entry": None, "Stop": None, "Target": None,
            "Underlying trend": trend.action, "RSI": trend.rsi,
        }
        try:
            ticker = client.ticker(name)
            quote_now = int(time() * 1000) if supplied_time is None else supplied_time
            age = quote_now - finite_number(ticker["timestamp"])
            if age < -30000 or age > 300000 or ticker.get("state") != "open":
                raise ValueError("Stale options quote or closed contract")
            bid, ask = finite_number(ticker["best_bid_price"]), finite_number(ticker["best_ask_price"])
            if not 0 < bid <= ask:
                raise ValueError("Missing, zero, or crossed two-sided quote")
            if finite_number(ticker["best_bid_amount"]) <= 0 or finite_number(ticker["best_ask_amount"]) <= 0:
                raise ValueError("No size available at bid or ask")
            spread = (ask - bid) / ((ask + bid) / 2) * 100
            greeks = {key: finite_number(ticker["greeks"][key]) for key in ["delta", "gamma", "theta", "vega"]}
            iv = finite_number(ticker["mark_iv"])
            mark = finite_number(ticker["mark_price"])
            interest = finite_number(ticker["open_interest"])
            volume = finite_number(ticker["stats"]["volume"])
            if iv <= 0 or mark <= 0 or interest < 0 or volume < 0 or not -1 <= greeks["delta"] <= 1:
                raise ValueError("Invalid options valuation or liquidity data")
            aligned = ((trend.action == "LONG" and instrument["option_type"] == "call" and greeks["delta"] > 0)
                       or (trend.action == "SHORT" and instrument["option_type"] == "put" and greeks["delta"] < 0))
            eligible = spread <= 10 and interest >= 10 and volume > 0 and 0.25 <= abs(greeks["delta"]) <= 0.75
            row.update({
                "Price": mark, "Bid": bid, "Ask": ask, "Spread %": round(spread, 2),
                "Bid size": finite_number(ticker['best_bid_amount']),
                "Ask size": finite_number(ticker['best_ask_amount']),
                "IV %": iv, "Delta": greeks["delta"], "Gamma": greeks["gamma"],
                "Theta": greeks["theta"], "Vega": greeks["vega"], "Open interest": interest,
                "24h volume": volume, "Quote UTC": datetime.fromtimestamp(ticker["timestamp"] / 1000, timezone.utc).isoformat(),
                "Signal": f"WATCH {row['Type']}" if aligned and eligible else "NO TRADE",
                "Reason": "Trend-aligned research candidate; not a valuation or execution signal."
                          if aligned and eligible else "Underlying trend or spread/delta/liquidity filters do not qualify.",
            })
            if aligned and eligible:
                try:
                    row['Underlying price USD'] = finite_number(ticker.get('index_price'))
                except (TypeError, ValueError):
                    row['Underlying price USD'] = None
                plan = premium_plan(row)
                closed = row['Signal candle time'] + INTERVAL_MS[interval]
                current = (closed <= quote_now < closed + INTERVAL_MS[interval]
                           and instrument['expiration_timestamp'] - quote_now >= minimum_days * 86400000)
                if plan and current:
                    row.update(plan)
                    row['Signal'] = f"{row['Type']} BUY"
                    row['Reason'] = ('24h premium scenario: live ask entry, bid-anchored Black-Scholes, '
                                     'zero rate, IV -10%, exit slippage 2%, modeled taker fees. '
                                     'Net reward/risk >=1.5; conditional estimate, not guaranteed profit.')
                else:
                    row['Reason'] = ('Trend-aligned WATCH only: fresh premium pricing inputs or '
                                     'a positive 24h plan with net reward/risk >=1.5 unavailable.')
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            row["Reason"] = str(error)
        results.append(row)
        if progress:
            progress(len(results), len(selected), name)
    results.sort(key=lambda row: row.get('Modeled net return %', float('-inf')), reverse=True)
    for rank, row in enumerate((item for item in results if item['Signal'] in {'CALL BUY', 'PUT BUY'}), 1):
        row['Premium rank'] = rank
    return results