from __future__ import annotations

import base64
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from urllib.parse import urlencode
import sqlite3

import requests
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from maxtrade.charts import candle_figure, chart_analysis, signal_records
from maxtrade.backtest import ReplaySettings, replay
from maxtrade.performance import replay_performance
from maxtrade.coindcx import CoinDCXClient, INTERVAL_MS, normalize_candles
from maxtrade.options import DeribitClient, scan_options, render_option_chain, render_option_selection
from maxtrade.presentation import display_number, signal_card, render_paper_blockers
from maxtrade.scanner import QUOTE_CURRENCIES
from maxtrade.research import render_market_research
from maxtrade.auth import require_chart_login


def render_touch_zoom() -> None:
    library = base64.b64encode(Path(__file__).with_name('hammer.min.js').read_bytes()).decode('ascii')
    components.html('<script>(() => { const window = parent.window; const document = parent.document; if (!window.Hammer) { const library = document.createElement("script"); '
            'library.textContent = atob("' + library + '"); document.head.appendChild(library); }' + '''
    (() => {
        const attach = () => {
            const plot = document.querySelector('.st-key-candle_chart .js-plotly-plot')
                || document.querySelector('[data-testid="stPlotlyChart"] .js-plotly-plot');
            if (!plot || !plot.layout || !plot._context || !window.Hammer || plot.maxtradePinch) return;
            window.maxtradeChartRanges ||= new Map();
            const restoreRanges = () => {
                if (!window.Plotly || plot.maxtradeRestoringRanges) return;
                const changes = {};
                for (const axis of ['xaxis', 'yaxis']) {
                    const revision = plot.layout[axis]?.uirevision || plot.layout.uirevision;
                    const range = window.maxtradeChartRanges.get(axis + ':' + revision);
                    if (range && JSON.stringify(range) !== JSON.stringify(plot.layout[axis]?.range)) {
                        changes[axis + '.range'] = range;
                        changes[axis + '.autorange'] = false;
                    }
                }
                if (!Object.keys(changes).length) return;
                plot.maxtradeRestoringRanges = true;
                window.Plotly.relayout(plot, changes).finally(() => { plot.maxtradeRestoringRanges = false; });
            };
            plot.on('plotly_relayout', changes => {
                for (const axis of ['xaxis', 'yaxis']) {
                    const revision = plot.layout[axis]?.uirevision || plot.layout.uirevision;
                    const key = axis + ':' + revision;
                    if (changes[axis + '.autorange'] === true) window.maxtradeChartRanges.delete(key);
                    else if (Object.keys(changes).some(name => name.startsWith(axis + '.range'))) {
                        const range = changes[axis + '.range'] || [
                            changes[axis + '.range[0]'] ?? plot.layout[axis].range[0],
                            changes[axis + '.range[1]'] ?? plot.layout[axis].range[1],
                        ];
                        window.maxtradeChartRanges.set(key, [...range]);
                    }
                }
            });
            plot.on('plotly_afterplot', () => setTimeout(restoreRanges, 0));
            const restoreDrawings = () => {
                const key = 'maxtrade:drawings:v1:' + JSON.stringify(plot.layout.meta?.drawing_scope);
                if (!plot.layout.meta?.drawing_scope || !window.Plotly || plot.maxtradeRestoring) return;
                try {
                    const saved = JSON.parse(window.localStorage.getItem(key) || '[]');
                    if (!Array.isArray(saved) || saved.length > 200) return;
                    const generated = (plot.layout.shapes || []).filter(shape => shape.name);
                    const drawings = saved.filter(shape => shape && !shape.name
                        && ['line', 'rect', 'path', 'circle'].includes(shape.type));
                    const shapes = generated.concat(drawings);
                    if (JSON.stringify(shapes) === JSON.stringify(plot.layout.shapes || [])) return;
                    plot.maxtradeRestoring = true;
                    window.Plotly.relayout(plot, {shapes}).finally(() => { plot.maxtradeRestoring = false; });
                } catch (_) {}
            };
            plot.on('plotly_relayout', changes => {
                if (plot.maxtradeRestoring || !plot.layout.meta?.drawing_scope
                    || !Object.keys(changes).some(key => key === 'shapes' || key.startsWith('shapes['))) return;
                try {
                    const drawings = (plot.layout.shapes || []).filter(shape => !shape.name).slice(0, 200);
                    window.localStorage.setItem('maxtrade:drawings:v1:'
                        + JSON.stringify(plot.layout.meta.drawing_scope), JSON.stringify(drawings));
                } catch (_) {}
            });
            plot.on('plotly_afterplot', restoreDrawings);
            if (!window.Plotly && !document.getElementById('maxtrade-plotly-library')) {
                const library = document.createElement('script');
                library.id = 'maxtrade-plotly-library';
                library.src = 'https://cdn.plot.ly/plotly-3.1.0.min.js';
                library.onload = () => { restoreDrawings(); restoreRanges(); };
                document.head.appendChild(library);
            }
            restoreDrawings();
            restoreRanges();
            const zoomWithWheel = event => {
                if (event.pointerType === 'touch') return;
                if (!event.ctrlKey) return;
                plot._context.scrollZoom = true;
                plot._context._scrollZoom.cartesian = true;
            };
            plot.addEventListener('wheel', zoomWithWheel, {capture: true, passive: true});
            const fullscreen = document.createElement('button');
            fullscreen.type = 'button';
            fullscreen.className = 'maxtrade-fullscreen';
            fullscreen.title = 'Fullscreen chart';
            fullscreen.setAttribute('aria-label', 'Fullscreen chart');
            fullscreen.innerHTML = '<span class="material-symbols-rounded">fullscreen</span>';
            const container = plot.closest('[data-testid="stPlotlyChart"]');
            container.style.position = 'relative';
            container.appendChild(fullscreen);
            document.getElementById('maxtrade-chart-details')?.remove();
            const details = document.createElement('dialog');
            details.id = 'maxtrade-chart-details';
            details.setAttribute('aria-label', 'Chart point details');
            const closeDetails = document.createElement('button');
            closeDetails.type = 'button';
            closeDetails.title = 'Close details';
            closeDetails.setAttribute('aria-label', 'Close details');
            closeDetails.innerHTML = '<span class="material-symbols-rounded">close</span>';
            const heading = document.createElement('strong');
            const fields = document.createElement('dl');
            details.append(closeDetails, heading, fields);
            container.appendChild(details);
            closeDetails.onclick = () => details.close();
            plot.on('plotly_click', event => {
                if (!window.matchMedia('(max-width: 640px)').matches || pinching) return;
                const point = event.points?.[0];
                if (!point) return;
                const trace = point.data;
                const custom = point.customdata || trace.customdata?.[point.pointNumber];
                let rows;
                if (trace.name?.endsWith(' setup') && custom) {
                    heading.textContent = trace.name + ' · not a PAPER fill';
                    rows = [['Available at', custom[0]], ['Reference entry', custom[1]],
                            ['SL', custom[2]], ['TP', custom[3]], ['RSI', custom[4]], ['Reason', custom[5]]];
                } else if (trace.name === 'Paper entry' || trace.name === 'Paper exit') {
                    heading.textContent = trace.name + ' · saved simulation';
                    rows = [['Time', point.x], ['Price', point.y], ['Position', custom?.[0]],
                            ['State', custom?.[1]], ['Net P&L', custom?.[2]]];
                } else if (trace.type === 'candlestick' || trace.type === 'ohlc') {
                    heading.textContent = 'Candle · ' + point.x;
                    rows = ['open', 'high', 'low', 'close'].map(field => [field.toUpperCase(), trace[field]?.[point.pointNumber]]);
                } else {
                    heading.textContent = trace.name || 'Chart point';
                    rows = [['Time', point.x], ['Value', point.y]];
                }
                fields.replaceChildren();
                for (const [label, value] of rows) {
                    const term = document.createElement('dt');
                    const description = document.createElement('dd');
                    term.textContent = label;
                    description.textContent = value == null ? 'N/A' : typeof value === 'number'
                        ? value.toLocaleString('en-US', {maximumFractionDigits: Math.abs(value) >= 1 ? 2 : 8})
                        : String(value);
                    fields.append(term, description);
                }
                if (!details.open) details.show();
                closeDetails.focus({preventScroll: true});
            });
            details.addEventListener('keydown', event => {
                if (event.key === 'Escape') details.close();
            });
            const resizeChart = () => {
                const expanded = document.fullscreenElement === container || container.classList.contains('maxtrade-expanded');
                fullscreen.title = expanded ? 'Exit fullscreen' : 'Fullscreen chart';
                fullscreen.setAttribute('aria-label', fullscreen.title);
                window.dispatchEvent(new Event('resize'));
            };
            fullscreen.onclick = async () => {
                try {
                    if (document.fullscreenElement) await document.exitFullscreen();
                    else if (container.classList.contains('maxtrade-expanded')) container.classList.remove('maxtrade-expanded');
                    else await container.requestFullscreen();
                } catch {
                    container.classList.toggle('maxtrade-expanded');
                }
                resizeChart();
            };
            document.addEventListener('fullscreenchange', resizeChart);
            document.addEventListener('keydown', event => {
                if (event.key === 'Escape' && container.classList.contains('maxtrade-expanded')) {
                    container.classList.remove('maxtrade-expanded');
                    resizeChart();
                }
            });
            const manager = new window.Hammer.Manager(plot, {touchAction: 'pan-y'});
            manager.add(new window.Hammer.Pinch({threshold: 0}));
            let pinching = false;
            const routeTouch = event => {
                if (event.touches.length > 1) pinching = true;
                if (!pinching) return;
                event.preventDefault();
                event.stopPropagation();
                manager.input.handler(event);
                if (!event.touches.length) pinching = false;
            };
            for (const type of ['touchstart', 'touchmove', 'touchend', 'touchcancel']) {
                plot.addEventListener(type, routeTouch, {capture: true, passive: false});
            }
            let previousScale = 1;
            let originalZoom;
            let originalCartesianZoom;
            manager.on('pinchstart', () => {
                previousScale = 1;
                originalZoom = plot._context.scrollZoom;
                originalCartesianZoom = plot._context._scrollZoom.cartesian;
                plot._context.scrollZoom = true;
                plot._context._scrollZoom.cartesian = true;
            });
            manager.on('pinchmove', event => {
                const surface = plot.querySelector('.nsewdrag');
                if (!surface || !Number.isFinite(event.scale) || event.scale <= 0) return;
                const delta = -Math.log(event.scale / previousScale) * 600;
                previousScale = event.scale;
                surface.dispatchEvent(new WheelEvent('wheel', {
                    bubbles: true, cancelable: true, deltaY: delta,
                    clientX: event.center.x, clientY: event.center.y
                }));
            });
            manager.on('pinchend pinchcancel', () => {
                plot._context.scrollZoom = originalZoom;
                plot._context._scrollZoom.cartesian = originalCartesianZoom;
            });
            plot.maxtradePinch = manager;
        };
        if (!window.maxtradeTouchObserver) {
            window.maxtradeTouchObserver = new MutationObserver(attach);
            window.maxtradeTouchObserver.observe(document.body, {childList: true, subtree: true});
        }
        attach();
    })();
    })();</script><style>
    .maxtrade-fullscreen {position:absolute;right:8px;bottom:8px;z-index:10;background:#fff;color:#202631;border:1px solid #d5dfe5;width:44px;height:44px;display:grid;place-items:center;cursor:pointer;}
    #maxtrade-chart-details {position:fixed;top:auto;bottom:calc(68px + env(safe-area-inset-bottom));left:8px;right:8px;width:auto;max-width:620px;max-height:38vh;overflow:auto;margin:0 auto;padding:12px;background:#fff;color:#202631;border:1px solid #d5dfe5;border-radius:6px;z-index:10001;box-sizing:border-box;box-shadow:0 -3px 18px #0002;}
    #maxtrade-chart-details strong {display:block;margin-right:48px;font-size:13px;overflow-wrap:anywhere;}
    #maxtrade-chart-details button {float:right;width:44px;height:44px;background:transparent;border:0;color:inherit;display:grid;place-items:center;cursor:pointer;}
    #maxtrade-chart-details dl {display:grid;grid-template-columns:100px minmax(0,1fr);gap:6px;margin:12px 0 0;font-size:12px;}
    #maxtrade-chart-details dt {color:#64767b;}
    #maxtrade-chart-details dd {margin:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums;}
    @media(max-width:640px){.st-key-candle_chart .hoverlayer {display:none;}}
    [data-testid="stPlotlyChart"]:fullscreen #maxtrade-chart-details, .maxtrade-expanded #maxtrade-chart-details {bottom:8px;}
    [data-testid="stPlotlyChart"]:fullscreen, .maxtrade-expanded {background:#fff;width:100vw !important;height:100vh !important;}
    .maxtrade-expanded {position:fixed !important;inset:0;z-index:10000;}
    [data-testid="stPlotlyChart"]:fullscreen .js-plotly-plot, .maxtrade-expanded .js-plotly-plot {height:calc(100vh - 56px) !important;}
    </style><script>
    (() => { const document = parent.document;
    if (!document.getElementById('maxtrade-chart-interaction-style')) {
        const style = document.createElement('style');
        style.id = 'maxtrade-chart-interaction-style';
        style.textContent = globalThis.document.querySelector('style').textContent;
        document.head.appendChild(style);
    }
    })();
    </script>''', height=0)


def chart_workspace_url(product: str, pair: str, interval: str, preferences: dict) -> str:
    return '?' + urlencode({'view': 'chart', 'product': product, 'pair': pair, 'interval': interval,
                            'layout': json.dumps(preferences)})


def render_chart_page(workspace: bool = False) -> None:
    st.markdown('''<style>
        .block-container:has(.st-key-chart_market_header) > [data-testid="stVerticalBlock"] {gap:.45rem;}
        .st-key-chart_market_header [data-testid="stVerticalBlock"], .st-key-chart_toolbar [data-testid="stVerticalBlock"] {gap:0;}
        .st-key-chart_market_header button, .st-key-chart_toolbar button {min-height:36px !important;}
        .st-key-chart_market_header [data-baseweb="select"] > div {min-height:36px;}
        </style>''', unsafe_allow_html=True)
    if workspace:
        st.markdown('<style>.block-container {max-width: none; padding: 1rem;} header[data-testid="stHeader"] {display:none;}</style>', unsafe_allow_html=True)
        if st.button('Back to desk', icon=':material/arrow_back:', key='chart_back'):
            st.query_params.pop('view', None)
            st.session_state['navigation'] = 'Chart'
            st.rerun()
    asset_class = st.radio('Asset class', ['Crypto', 'Indian markets'], horizontal=True, key='chart_asset_class')
    if asset_class == 'Indian markets':
        from maxtrade.stock_page import render_stock_page
        render_stock_page()
        return
    product, interval, pair, live = render_chart_controls(workspace)
    if product == "Options":
        from maxtrade.coindcx_options_view import render_coindcx_options
        render_coindcx_options("chart")
        return
    st.fragment(run_every='10s' if live else None)(render_chart_snapshot)(product, interval, pair, live, workspace)
    if not workspace:
        render_market_research(product, pair)


def render_chart_controls(workspace: bool = False) -> tuple[str, str, str, bool]:
    if (workspace or 'layout' in st.query_params) and not st.session_state.get('chart_route_loaded'):
        product = st.query_params.get('product', 'Spot')
        interval = st.query_params.get('interval', '1h')
        if product in ('Spot', 'Futures', 'Options'):
            st.session_state['chart_product'] = product
        if interval in INTERVAL_MS:
            st.session_state['chart_interval'] = interval if interval in ('1m', '5m', '15m', '30m', '1h', '4h', '1d') else 'Custom'
            if st.session_state['chart_interval'] == 'Custom':
                st.session_state['chart_custom_minutes'] = INTERVAL_MS[interval] // 60_000
        pair = st.query_params.get('pair', '')
        if product == 'Options' and pair in ('BTC', 'ETH'):
            st.session_state['chart_underlying'] = pair
        elif pair.startswith('B-') and len(pair) <= 64 and all(character.isalnum() or character in '-_' for character in pair):
            name = pair[2:].replace('_', '') if product == 'Spot' else pair
            catalog = dict(st.session_state.get(f'chart_catalog_{product}', {
                'BTCUSDT' if product == 'Spot' else 'B-BTC_USDT': 'B-BTC_USDT',
                'ETHUSDT' if product == 'Spot' else 'B-ETH_USDT': 'B-ETH_USDT'}))
            catalog[name] = pair
            st.session_state[f'chart_catalog_{product}'] = catalog
            st.session_state[f'chart_market_{product}'] = name
        try:
            preferences = json.loads(st.query_params.get('layout', '{}'))
            choices = {'chart_style': ['Candles', 'Line', 'Area'], 'chart_theme': ['Dark', 'Light'],
                       'chart_visible': [40, 80, 120], 'chart_log': [True, False],
                       'chart_signals': [True, False], 'chart_paper_fills': [True, False],
                       'chart_wheel_zoom': [True, False],
                       'chart_window': ['Latest candles', 'All loaded candles', 'Custom UTC range']}
            if isinstance(preferences, dict):
                for key, options in choices.items():
                    if preferences.get(key) in options:
                        st.session_state[key] = preferences[key]
                indicators = preferences.get('chart_indicators')
                if isinstance(indicators, list) and all(value in CHART_INDICATORS for value in indicators):
                    st.session_state['chart_indicators'] = indicators
                for key in ('chart_from', 'chart_to'):
                    if isinstance(preferences.get(key), str) and len(preferences[key]) <= 64:
                        st.session_state[key] = preferences[key]
        except (ValueError, TypeError):
            pass
        st.session_state['chart_route_loaded'] = True
    if workspace:
        st.markdown('<style>.block-container {max-width: none; padding: 1rem;} header[data-testid="stHeader"] {display:none;}</style>', unsafe_allow_html=True)
    st.markdown('''<style>
        .st-key-chart_interval [role="radiogroup"], .st-key-chart_product [role="radiogroup"] {flex-wrap:wrap !important; gap: .35rem;}
        .st-key-chart_interval [role="radiogroup"] > div, .st-key-chart_product [role="radiogroup"] > div {flex: 0 0 auto !important; min-width: 44px !important;}
        .st-key-chart_interval [data-testid="stRadioOption"], .st-key-chart_product [data-testid="stRadioOption"] {min-height: 44px; padding: 0 .65rem; width: auto !important;}
        .st-key-chart_interval [data-testid="stRadioOption"] p, .st-key-chart_product [data-testid="stRadioOption"] p {white-space: nowrap;}
        .st-key-chart_refresh button {min-height: 40px;}
        </style>''', unsafe_allow_html=True)
    st.markdown('''<style>
        .st-key-chart_interval {overflow:clip;}
        .st-key-chart_interval [role="radiogroup"] {flex-wrap:nowrap !important;overflow-x:auto;gap:.15rem;}
        .st-key-chart_interval [data-testid="stRadioOption"], .st-key-chart_product [data-testid="stRadioOption"] {min-height:36px !important;padding:.15rem .45rem !important;border:0;}
        .st-key-chart_interval [data-testid="stRadioOption"] p, .st-key-chart_product [data-testid="stRadioOption"] p {margin:0;font-size:.75rem;}
        .st-key-chart_toolbar [data-testid="stHorizontalBlock"] {flex-wrap:nowrap !important;}
        .st-key-chart_toolbar [data-testid="stColumn"] {min-width:0 !important;}
        .st-key-chart_toolbar [data-testid="stColumn"]:first-child {flex:8 1 0 !important;}
        .st-key-chart_toolbar [data-testid="stColumn"]:not(:first-child) {flex:1 1 0 !important;}
        </style>''', unsafe_allow_html=True)
    product = st.radio("Chart market type", ["Spot", "Futures", "Options"], horizontal=True,
                       label_visibility="collapsed", key="chart_product", width="stretch")
    if product == "Options":
        return product, "", "", False
    with st.container(key='chart_market_header'):
        header = st.columns([7, 1, 3])
    st.markdown('''<style>
        .st-key-chart_market_header [data-testid="stHorizontalBlock"] {flex-wrap:nowrap !important;align-items:center;gap:.4rem;}
        .st-key-chart_market_header [data-testid="stColumn"] {min-width:0 !important;}
        .st-key-chart_market_header [data-testid="stColumn"]:nth-child(1) {flex:7 1 0 !important;}
        .st-key-chart_market_header [data-testid="stColumn"]:nth-child(2) {flex:0 0 44px !important;}
        .st-key-chart_market_header [data-testid="stColumn"]:nth-child(3) {flex:0 0 90px !important;}
        .st-key-chart_product [role="radiogroup"] {border:0 !important;align-items:center;flex-wrap:nowrap !important;}
        .st-key-chart_product [data-testid="stRadioOption"] {border:0 !important;border-radius:4px !important;min-height:40px !important;display:flex;align-items:center;}
        .st-key-chart_product [data-testid="stRadioOption"]:has(input:checked) {border:0 !important;background:#e7efff !important;color:#235bd2;}
        </style>''', unsafe_allow_html=True)
    live = header[2].toggle("Live · 10s", value=True, key="chart_live")
    intervals = ['1m', '5m', '15m', '30m', '1h', '4h', '1d', 'Custom']
    controls = header[:2]
    if product == "Options":
        market = controls[0].selectbox("Chart underlying", ["BTC", "ETH"], key="chart_underlying", label_visibility='collapsed')
        pair = market
        st.caption(f"Deribit · {market}-PERPETUAL · USD underlying, not option premium")
    else:
        if controls[1].button("", icon=":material/search:", help='Browse markets', key="chart_browse"):
            client = CoinDCXClient()
            try:
                with st.spinner("Loading active markets…"):
                    if product == "Spot":
                        catalog = {row["coindcx_name"]: row["pair"] for row in client.spot_markets()
                                   if row.get("status") == "active" and row.get("base_currency_short_name") in QUOTE_CURRENCIES
                                   and row.get("coindcx_name") and row.get("pair")}
                    else:
                        catalog = {name: name for name in client.futures_instruments()}
                    if not catalog:
                        raise ValueError("No active markets available")
                    st.session_state[f"chart_catalog_{product}"] = catalog
            except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                st.error(f"Market discovery unavailable: {error}")
            finally:
                client.session.close()
        default_catalog = {"BTCUSDT": "B-BTC_USDT", "ETHUSDT": "B-ETH_USDT"} if product == "Spot" else {
            "B-BTC_USDT": "B-BTC_USDT", "B-ETH_USDT": "B-ETH_USDT"}
        catalog = st.session_state.get(f"chart_catalog_{product}", default_catalog)
        names = sorted(catalog)
        preferred = "BTCUSDT" if product == "Spot" else "B-BTC_USDT"
        market = controls[0].selectbox("Chart market", names, index=names.index(preferred) if preferred in names else 0,
                          key=f"chart_market_{product}", label_visibility='collapsed')
        pair = catalog[market]
    if 'chart_interval' not in st.session_state:
        st.session_state['chart_interval'] = '1h'
    with st.container(key='chart_toolbar'):
        timeframe_controls, display_controls, layout_controls = st.columns([8, 1, 1])
    interval = timeframe_controls.radio("Chart timeframe", intervals, horizontal=True,
                                       label_visibility='collapsed', key="chart_interval", width="stretch")
    if interval == 'Custom':
        minutes = st.selectbox('Custom interval (minutes)', [2, 3, 45, 120, 180], key='chart_custom_minutes')
        interval = f'{minutes}m'
    with display_controls.popover('', icon=':material/tune:', help='Indicators & display', width='stretch'):
        toolbar = st.columns(3)
        toolbar[0].selectbox("Chart style", ["Candles", "Line", "Area"], key="chart_style")
        toolbar[1].selectbox("Chart theme", ["Light", "Dark"], key="chart_theme")
        toolbar[2].selectbox("Visible candles", [80, 40, 120], key="chart_visible")
        st.multiselect("Indicators", CHART_INDICATORS,
                       default=["EMA 20", "EMA 50", "Daily pivots", "Volume", "RSI 14"], key="chart_indicators")
        toggles = st.columns(3)
        toggles[0].toggle("Log price scale", key="chart_log")
        toggles[1].toggle('BUY / SELL setups', value=True, key='chart_signals')
        toggles[2].toggle('Saved paper fills', value=True, key='chart_paper_fills')
        st.toggle('Wheel zoom', value=True, key='chart_wheel_zoom')
        st.selectbox('Time window', ['Latest candles', 'All loaded candles', 'Custom UTC range'], key='chart_window')
        if st.session_state['chart_window'] == 'Custom UTC range':
            dates = st.columns(2)
            dates[0].text_input('From (UTC)', placeholder='2026-10-07T00:00:00+00:00', key='chart_from')
            dates[1].text_input('To (UTC)', placeholder='2026-10-07T12:00:00+00:00', key='chart_to')
    preferences = {key: st.session_state[key] for key in ('chart_style', 'chart_theme', 'chart_visible',
                   'chart_indicators', 'chart_log', 'chart_signals', 'chart_paper_fills',
                   'chart_wheel_zoom', 'chart_window')}
    if st.session_state['chart_window'] == 'Custom UTC range':
        preferences.update({key: st.session_state[key] for key in ('chart_from', 'chart_to')})
    url = chart_workspace_url(product, pair, interval, preferences)
    if workspace:
        st.query_params.update({'product': product, 'pair': pair, 'interval': interval,
                                'layout': json.dumps(preferences)})
    with layout_controls.popover('', icon=':material/save:', help='Chart layout', width='stretch'):
        tools = st.columns(2)
        tools[0].link_button('Open chart in new tab', url, icon=':material/open_in_new:', width='stretch')
        if st.button('Save layout to URL', icon=':material/bookmark:', key='chart_bookmark'):
            st.query_params.update({'product': product, 'pair': pair, 'interval': interval,
                                    'layout': json.dumps(preferences)})
        tools[1].download_button('Save layout', json.dumps({'url': url, 'preferences': preferences}, indent=2),
                                 file_name='maxtrade-chart-layout.json', mime='application/json',
                                 icon=':material/save:', key='chart_layout_download', width='stretch')
        uploaded = st.file_uploader('Load saved layout', type=['json'], key='chart_layout_upload', max_upload_size=1)
        if uploaded is not None and st.session_state.get('chart_layout_imported') != uploaded.getvalue():
            try:
                document = json.loads(uploaded.getvalue())
                imported = document['preferences']
                if not isinstance(imported, dict):
                    raise ValueError('Invalid chart layout')
                st.query_params['layout'] = json.dumps(imported)
                st.session_state.pop('chart_route_loaded', None)
                st.session_state['chart_layout_imported'] = uploaded.getvalue()
                for key in preferences:
                    st.session_state.pop(key, None)
                st.rerun()
            except (ValueError, KeyError, TypeError):
                st.error('Invalid saved chart layout.')
    return product, interval, pair, live


CHART_INDICATORS = ['EMA 20', 'EMA 50', 'EMA 200', 'Bollinger Bands', 'VWAP (UTC day)',
                    'Support / resistance', 'Daily pivots', 'Volume', 'RSI 14', 'MACD']


def render_trade_status(product: str, pair: str, latest, stale: bool) -> None:
    from maxtrade.paper import PaperLedger, coordinate
    from maxtrade.history import ScanHistory

    st.subheader("Trade decision")
    candidate = not stale and latest.action in {"LONG", "SHORT"}
    direction = {'LONG': 'BUY', 'SHORT': 'SELL'}.get(latest.action, 'WAIT')
    status = f"{direction} SETUP" if candidate else "WAIT / NO TRADE"
    st.caption('Research setup · USD underlying' if product == 'Options' else 'Research setup · market quote currency')
    if candidate:
        st.info(f"Technical: {status} | {latest.reason}")
    else:
        st.warning(f"Technical: {status} | " + ("Closed candles are stale." if stale else latest.reason))
    if candidate:
        columns = st.columns(3)
        for column, label, value in zip(columns, ("Research entry", "Stop", "Target"),
                                        (None, None, None) if product == 'Options' else (latest.entry, latest.stop, latest.target)):
            column.metric(label, 'N/A' if value is None else display_number(value, 2 if abs(value) >= 1 else 8))
        if product == 'Options':
            st.caption('Option premium Entry / SL / TP: N/A. Underlying bias is not contract approval.')
        else:
            with st.expander('Setup invalidation'):
                st.caption('Setup invalidation: next completed candle fails ' +
                           ('price > EMA20 > EMA50 or RSI 50-70.' if latest.action == 'LONG' else
                            'price < EMA20 < EMA50 or RSI 30-50.'))
    st.caption('Research only, not a fill. PAPER spot entries are BUY-only; SELL is bearish research.')
    try:
        ledger = PaperLedger()
        now = datetime.now(timezone.utc)
        account = ledger.account(now)
        enabled = ledger.automation_enabled()
        st.markdown('##### PAPER entry decision')
        st.caption(f"Paper automation: {'ENABLED' if enabled else 'PAUSED'} | "
                 f"Kill switch: {'ON' if account['kill_switch'] else 'OFF'} | "
                 f"Position slot: {'OCCUPIED' if account['occupied'] else 'FREE'}")
        st.caption(f"Daily P/L: {display_number(account.get('daily_pnl'))} USDT | "
               f"Equity: {display_number(account.get('equity'))} USDT | "
               f"Daily loss limit: 3% of starting capital ({display_number(account.get('capital'))} USDT)")
        history = ScanHistory(ledger.path)
        report = st.session_state.get("research_report")
        if not report or (report.get("product"), report.get("symbol")) != (product, pair):
            report = next((saved['report'] for saved in history.recent_research()
                           if (saved['report'].get('product'), saved['report'].get('symbol')) == (product, pair)
                           and saved['report'].get('paper_policy') == 'autonomous-paper-v1'), None)
        if report and (report.get("product"), report.get("symbol")) == (product, pair):
            evidence = dict(report, ai_mode=ledger.ai_mode())
            risk = coordinate(evidence, now, account=account, autonomous=enabled)
            blockers = list(risk["blockers"])
            if report.get('paper_policy') == 'autonomous-paper-v1':
                blockers.extend(report.get('blockers', []))
            if stale:
                blockers.append("Chart candles are stale")
            if not enabled:
                blockers.append("Paper automation paused")
            if risk.get('decision') != 'BUY' and not blockers:
                blockers.append('Risk review does not approve a BUY entry')
            blockers = list(dict.fromkeys(blockers))
            st.write(f"Paper: {'BUY ELIGIBLE · not filled' if not blockers else 'WAIT / NO TRADE'}")
            st.caption(f"Full assessment: {report['created_at']} | expires {report['expires_at']}")
            age = (now - datetime.fromisoformat(report['created_at'])).total_seconds()
            st.caption(f'Assessment age: {age / 60:.1f} minutes' if age >= 0 else 'Assessment timestamp is in the future; unverified.')
            checklist = []
            for timeframe in ('1h', '4h'):
                matches = [item for item in report['evidence'] if item['interval'] == timeframe]
                item = matches[0] if len(matches) == 1 else None
                fresh = bool(item and datetime.fromisoformat(item['event_time']) <= now
                             < datetime.fromisoformat(item['expires_at']))
                checklist.append({'Timeframe': timeframe, 'Direction': item['action'] if item else 'MISSING',
                                  'Paper gate': 'PASS' if fresh and item['action'] == 'LONG' else 'BLOCKED',
                                  'Freshness': 'FRESH' if fresh else 'STALE / MISSING',
                                  'Reason': item.get('reason', 'Not supplied') if item else 'Timeframe evidence unavailable',
                                  'Candle closed': item['event_time'] if item else None,
                                  'Expires': item['expires_at'] if item else None})
            with st.expander('1h / 4h evidence checks'):
                st.dataframe(checklist, hide_index=True, width='stretch')
            render_paper_blockers(blockers)
            if blockers:
                with st.expander('Blocker evidence'):
                    derivatives = report.get('derivatives')
                    if isinstance(derivatives, dict):
                        try:
                            fresh = datetime.fromisoformat(derivatives['retrieved_at']) <= now < datetime.fromisoformat(derivatives['expires_at'])
                            freshness = 'FRESH' if fresh else 'STALE / FUTURE'
                        except (KeyError, TypeError, ValueError):
                            freshness = 'INVALID TIMESTAMPS'
                        st.caption(f"Derivatives: {freshness} | "
                                   f"Retrieved {derivatives.get('retrieved_at', 'N/A')} | Expires {derivatives.get('expires_at', 'N/A')}")
                        st.text(f"Instrument: {derivatives.get('instrument', 'Not supplied')} | "
                                f"Liquidity gate: {'PASS' if derivatives.get('liquid') is True else 'BLOCKED'}")
                    else:
                        st.text('Derivatives unavailable: ' + str(report.get('derivatives_error') or 'No evidence saved'))
                    if evidence['ai_mode'] == 'Azure-assisted':
                        review = report.get('ai_review')
                        if isinstance(review, dict):
                            st.text('AI verdict: ' + str(review.get('verdict', 'Not supplied')))
                            st.text(str(review.get('summary') or 'No review summary saved'))
                            if review.get('shadow_only'):
                                st.text('AI review is shadow-only; it cannot clear PAPER entry')
                            for concern in review.get('concerns') or []:
                                st.text('AI concern: ' + str(concern))
                        else:
                            st.text('AI review unavailable: ' + str(report.get('ai_error') or 'No structured review saved'))
        else:
            st.write("Paper: WAIT / NO TRADE | No matching full research assessment.")
            blockers = ['Matching full research assessment unavailable']
            if stale:
                blockers.append('Chart candles stale or refresh failed')
            if account['kill_switch']:
                blockers.append('PAPER kill switch ON')
            if not enabled:
                blockers.append('Paper automation paused')
            if account['occupied']:
                blockers.append('PAPER position slot occupied')
            render_paper_blockers(blockers)
        st.markdown('##### Actual PAPER position')
        positions = [position for position in ledger.positions()
                     if product == 'Spot' and position['symbol'] == pair and position['state'] in {'OPEN', 'PENDING'}]
        if not positions:
            st.caption('No active PAPER position for this market.')
        for position in positions:
            opened = position['state'] == 'OPEN'
            st.write(f"PAPER #{position['id']} · {position['state']} · " +
                     ('BUY filled · simulated' if opened else 'Queued · not filled'))
            columns = st.columns(3)
            for column, label, value in zip(columns, ('Filled entry', 'Saved SL', 'Saved TP'),
                                           (position['entry'] if opened else None, position['stop'], position['target'])):
                column.metric(label, 'N/A' if value is None else display_number(value, 2 if abs(value) >= 1 else 8))
            timestamp = position.get('opened_at') if opened else position.get('submitted_at')
            st.caption(f"{'Opened' if opened else 'Queued'} {timestamp or 'N/A'}")
        heartbeat = history.worker_status()
        if not heartbeat:
            st.warning("Worker has not completed a cycle on this database.")
        elif (now - datetime.fromisoformat(heartbeat["finished_at"])).total_seconds() > 1800:
            st.warning(f"Worker inactive: last completed cycle {heartbeat['finished_at']}.")
        else:
            st.caption(f"Last paper cycle {heartbeat['finished_at']} | failures: {heartbeat['failures']}")
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        st.warning(f"Paper: NO TRADE | Risk status unavailable: {error}")


def persist_chart_signals(snapshot: dict, previous: dict | None = None) -> None:
    from maxtrade.history import ScanHistory
    from maxtrade.notifications import crypto_signal_alert, deliver_dashboard_notifications
    product, interval, pair = snapshot['selection']
    if product not in {'Futures', 'Options'}:
        return
    now = datetime.fromisoformat(snapshot['fetched'])
    if product == 'Options':
        rows = snapshot.get('contracts', [])
    else:
        latest = snapshot['analyses'][-1]
        rows = [{'Market': pair, 'Pair': pair, 'Source': 'CoinDCX', 'Signal': latest.action,
                 'Signal candle time': snapshot['candles'][-1]['time'], 'Entry': latest.entry,
                 'Stop': latest.stop, 'Target': latest.target, 'Reason': latest.reason}]
    rows = [row for row in rows if crypto_signal_alert(product, interval, row, now) is not None]
    if not rows:
        return
    identity = (snapshot['selection'], sorted((row['Pair'], row['Signal candle time'], row['Signal']) for row in rows))
    history = ScanHistory()
    if previous is None or previous.get('saved_signals') != identity:
        history.save(product, interval, len(rows), snapshot['fetched'], rows)
    snapshot['saved_signals'] = identity
    deliver_dashboard_notifications(history)


def render_chart_snapshot(product: str, interval: str, pair: str, live: bool, workspace: bool = False) -> None:
    require_chart_login()
    selection = (product, interval, pair)
    if st.session_state.get('chart_zoom_selection') != selection:
        st.session_state['chart_zoom_selection'] = selection
        st.session_state['chart_price_zoom'] = 1.0
        st.session_state['chart_price_offset'] = 0.0
    st.session_state.setdefault('chart_price_offset', 0.0)
    st.markdown('<style>.st-key-chart_price_controls [data-testid="stHorizontalBlock"] {flex-wrap:nowrap !important;gap:.25rem !important;}'
                '.st-key-chart_price_controls [data-testid="stColumn"] {min-width:0 !important;flex:1 1 0 !important;}'
                '.st-key-chart_price_controls button {padding:.25rem !important;}'
                '@media(max-width:640px){[data-testid="stPlotlyChart"] .modebar-btn {padding:3px !important;}}'
                '</style>', unsafe_allow_html=True)
    with st.container(key='chart_price_controls'):
        zoom_in_control, zoom_out_control, up_control, down_control, reset_control, refresh_control = st.columns(6)
    if up_control.button('', icon=':material/arrow_upward:', help='Pan price range up', key='chart_pan_up', width='stretch'):
        st.session_state['chart_price_offset'] += .3
    if down_control.button('', icon=':material/arrow_downward:', help='Pan price range down', key='chart_pan_down', width='stretch'):
        st.session_state['chart_price_offset'] -= .3
    refresh = refresh_control.button('', icon=':material/refresh:', help='Refresh chart', key='chart_refresh', width='stretch')
    if zoom_in_control.button('', icon=':material/zoom_in:', help='Zoom in vertically', key='chart_zoom_in',
                               width='stretch', disabled=st.session_state['chart_price_zoom'] >= 8):
        st.session_state['chart_price_zoom'] = min(8.0, st.session_state['chart_price_zoom'] * 1.25)
    if zoom_out_control.button('', icon=':material/zoom_out:', help='Zoom out vertically', key='chart_zoom_out',
                               width='stretch', disabled=st.session_state['chart_price_zoom'] <= .25):
        st.session_state['chart_price_zoom'] = max(.25, st.session_state['chart_price_zoom'] / 1.25)
    if reset_control.button('', icon=':material/fit_screen:', help='Reset price scale', key='chart_zoom_reset', width='stretch'):
        st.session_state['chart_price_zoom'] = 1.0
        st.session_state['chart_price_offset'] = 0.0
    previous = st.session_state.get("chart_snapshot")
    option_settings = render_option_selection(pair, 'chart') if product == 'Options' and interval in ('1h', '4h') else None
    chain_refresh = bool(st.session_state.get('chart_chain_load')) if option_settings else False
    if (refresh or live or chain_refresh or not previous or previous["selection"] != selection
            or previous.get('option_settings') != option_settings):
        client = DeribitClient() if product == "Options" else CoinDCXClient()
        try:
            with st.spinner("Loading market candles…"):
                if product == "Options":
                    display_candles = client.underlying_candles(pair, interval, include_open=True)
                elif product == "Spot":
                    display_candles = client.spot_candles(pair, interval, include_open=True)
                else:
                    display_candles = client.futures_candles(pair, interval, include_open=True)
                chart_analysis(display_candles, interval, allow_short=product != "Spot")
                candles = normalize_candles(display_candles, interval, count=len(display_candles))
                analyses = chart_analysis(candles, interval, allow_short=product != "Spot")
                st.session_state["chart_snapshot"] = {"selection": selection, "candles": candles, "analyses": analyses,
                                                     "display_candles": display_candles,
                                                     "option_settings": option_settings,
                                                     "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                if product == "Options" and interval in ('1h', '4h'):
                    try:
                        if option_settings[1] is None:
                            raise ValueError('No eligible expiry selected; premium plans unavailable.')
                        age = (datetime.now(timezone.utc) - datetime.fromisoformat(previous["contracts_fetched"])).total_seconds() if previous and previous.get("contracts_fetched") else 60
                        if (not refresh and not chain_refresh and previous and previous["selection"] == selection
                                and previous.get('option_settings') == option_settings and age < 60):
                            contracts = previous["contracts"]
                            fetched = previous["contracts_fetched"]
                        else:
                            contracts = scan_options(client, pair, interval, 10,
                                                     minimum_days=option_settings[0], expiry_ms=option_settings[1])
                            fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
                        st.session_state["chart_snapshot"].update(contracts=contracts, contracts_fetched=fetched)
                    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                        st.session_state["chart_snapshot"]["contract_error"] = str(error)
                try:
                    persist_chart_signals(st.session_state['chart_snapshot'], previous)
                except (OSError, sqlite3.Error, ValueError):
                    st.warning('Chart loaded, but crypto signal history/alerts could not be saved.')
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            if previous and previous['selection'] == selection:
                st.session_state["chart_snapshot"] = {**previous, 'refresh_failed': True}
                st.warning(f"Refresh unavailable; showing saved snapshot from {previous['fetched']}: {error}")
            else:
                st.error(f"Chart unavailable; no signal generated: {error}")
        finally:
            client.session.close()
    snapshot = st.session_state.get("chart_snapshot")
    if not snapshot or snapshot["selection"] != selection:
        st.info("No matching chart snapshot.")
        return
    refresh_failed = bool(snapshot.get('refresh_failed'))
    candles, analyses = snapshot["candles"], snapshot["analyses"]
    latest = analyses[-1]
    close_time = datetime.fromtimestamp((int(candles[-1]["time"]) + INTERVAL_MS[interval]) / 1000, timezone.utc)
    stale = (datetime.now(timezone.utc) - close_time).total_seconds() > INTERVAL_MS[interval] / 1000
    if stale:
        st.warning("Snapshot is outdated. Refresh before assessing a new setup.")
    display_candles = snapshot["display_candles"]
    forming = int(display_candles[-1]["time"]) > int(candles[-1]["time"])
    last = display_candles[-1]
    change = (float(last['close']) / float(last['open']) - 1) * 100
    quote = display_number(last['close'], 2 if abs(last['close']) >= 1 else 8)
    ohlc = ''.join(f'<div><span>{field.upper()}</span><strong>{display_number(last[field], 2 if abs(last[field]) >= 1 else 8)}</strong></div>'
                   for field in ('open', 'high', 'low'))
    st.html(f'''<style>
        .market-strip {{display:flex;align-items:center;justify-content:space-between;gap:.4rem;border-top:1px solid #dce5e8;border-bottom:1px solid #dce5e8;padding:.35rem 0;flex-wrap:wrap;}}
        .market-quote strong {{font-size:1.2rem;font-variant-numeric:tabular-nums;}}
        .market-quote small {{display:block;color:#64767b;font-size:.7rem;}}
        .market-ohlc {{display:flex;gap:.65rem;flex-wrap:wrap;}}
        .market-ohlc span {{display:block;color:#64767b;font-size:.65rem;}}
        .market-ohlc strong {{font-size:.8rem;font-variant-numeric:tabular-nums;}}
        </style><div class="market-strip"><div class="market-quote"><small>{escape(pair)} / {escape(interval)}</small>
    <strong>{quote}</strong> <span style="color:{'#00896b' if change >= 0 else '#db4056'}">{change:+.2f}%</span>
    <small>{'Saved snapshot' if refresh_failed else 'Live · 10s' if live else 'Paused'} · {'Forming candle' if forming else 'Closed candle'} · Candle change</small></div>
    <div class="market-ohlc">{ohlc}</div></div>''')
    style = st.session_state.get("chart_style", "Candles")
    theme = st.session_state.get("chart_theme", "Dark")
    indicators = tuple(st.session_state.get("chart_indicators", ["EMA 20", "EMA 50", "Daily pivots", "Volume", "RSI 14"]))
    logarithmic = st.session_state.get("chart_log", False)
    visible = st.session_state.get("chart_visible", 80)
    records = signal_records(candles, chart_analysis(candles, interval, allow_short=True), interval)
    paper_positions = []
    if product == 'Spot' and st.session_state.get('chart_paper_fills', True):
        from maxtrade.paper import PaperLedger
        try:
            paper_positions = [position for position in PaperLedger().positions() if position['symbol'] == pair]
        except (OSError, sqlite3.Error, ValueError):
            st.warning('Saved paper fills unavailable on this database.')
    figure = candle_figure(display_candles, analyses, interval, options=product == "Options",
                           chart_type=style, indicators=indicators, theme=theme,
                           logarithmic=logarithmic, visible_bars=visible,
                           signals=records if st.session_state.get('chart_signals', True) and not (stale or refresh_failed) else None,
                           paper_positions=paper_positions,
                           price_zoom=st.session_state['chart_price_zoom'],
                           price_offset=st.session_state['chart_price_offset'])
    figure.update_layout(uirevision=repr((selection, style, indicators, logarithmic, visible)),
                          editrevision="|".join(selection))
    window = st.session_state.get('chart_window', 'Latest candles')
    figure.update_layout(uirevision=repr((selection, style, indicators, logarithmic, visible,
                                          window, st.session_state.get('chart_from'), st.session_state.get('chart_to'))))
    figure.update_yaxes(uirevision=repr((selection, style, indicators, logarithmic, visible,
                                        st.session_state['chart_price_zoom'], st.session_state['chart_price_offset'])), row=1, col=1)
    if window == 'All loaded candles':
        figure.update_xaxes(autorange=True)
    elif window == 'Custom UTC range':
        try:
            start = datetime.fromisoformat(st.session_state.get('chart_from', ''))
            end = datetime.fromisoformat(st.session_state.get('chart_to', ''))
            if start.tzinfo is None or end.tzinfo is None or start >= end:
                raise ValueError('Use timezone-aware UTC timestamps with From before To.')
            figure.update_xaxes(range=[start, end], autorange=False)
        except ValueError as error:
            st.warning(f'Custom time range unavailable: {error}')
    if workspace:
        figure.update_layout(height=620)
    figure.update_layout(meta={'drawing_scope': list(selection)})
    st.plotly_chart(figure,
                    width="stretch", config={"displaylogo": False, "scrollZoom": st.session_state.get('chart_wheel_zoom', True),
                                              "displayModeBar": True,
                                              "modeBarButtonsToAdd": ["drawline", "drawrect", "drawopenpath", "eraseshape"],
                                              "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d"],
                                              "toImageButtonOptions": {"filename": "maxtrade_chart", "scale": 2}},
                    key="candle_chart")
    render_touch_zoom()
    with st.popover('', icon=':material/download:', help='Chart exports'):
        st.download_button('Save interactive chart', figure.to_html(include_plotlyjs=True, full_html=True),
                       file_name='maxtrade-chart.html', mime='text/html', icon=':material/download:',
                       key='chart_html')
        export = pd.DataFrame(display_candles)
        export['time'] = pd.to_datetime(export['time'], unit='ms', utc=True)
        st.download_button('Candle CSV', export.to_csv(index=False), file_name='maxtrade_candles.csv',
                           mime='text/csv', icon=':material/download:', key='chart_csv')
    if 'Daily pivots' in st.session_state.get('chart_indicators', []):
        pivots = [trace for trace in figure.data if trace.name == 'Pivot P']
        if not pivots or not any(pd.notna(value) for value in pivots[0].y):
            st.caption('Daily pivots unavailable: no complete previous UTC day in loaded candles.')
        else:
            st.caption('Daily P / R1–R3 / S1–S3 · previous complete UTC day high, low and close')
    from maxtrade.options import render_oi_profiles
    if product in {'Options', 'Futures'}:
        currency = pair if product == 'Options' else pair.removeprefix('B-').split('_')[0]
        render_oi_profiles(currency, product)
    render_trade_status(product, pair, latest, stale or refresh_failed)
    st.caption(f"Data: {'STALE' if stale else 'REFRESH FAILED · saved snapshot' if refresh_failed else 'FRESH'} · "
               f"Last closed candle {close_time.isoformat(timespec='minutes')} · fetched {snapshot['fetched']}")
    if product == 'Options' and interval in ('1h', '4h'):
        render_option_chain(pair, 'chart', option_settings)
        st.subheader('Contract premium plans')
        st.caption('Ranked 24h scenarios among scanned liquid contracts; BTC/ETH premium, not underlying USD. WATCH has no premium plan. No guaranteed return or automated order.')
        if stale or refresh_failed or snapshot.get('option_settings') != option_settings:
            st.warning('Matching fresh contract plans unavailable; saved plans hidden.')
        elif snapshot.get('contract_error'):
            st.warning(f"Contract quotes unavailable: {snapshot['contract_error']}")
        else:
            st.markdown('<div class="signal-grid">' + ''.join(signal_card(row) for row in snapshot.get('contracts', [])) + '</div>',
                        unsafe_allow_html=True)
            st.caption(f"Contract quotes fetched {snapshot['contracts_fetched']} · snapshot, not streaming. Options may lose their full premium.")
    if workspace:
        return
    if latest.action not in {'LONG', 'SHORT'} and records and st.session_state.get('chart_signals', True):
        st.caption(f"Previous {records[-1]['Signal']} setup levels · confirmed {records[-1]['Available at']} · historical, not a current entry.")
    elif latest.action not in {'LONG', 'SHORT'} and not any(position['state'] in {'OPEN', 'PENDING'} for position in paper_positions):
        st.caption('No active PAPER position or confirmed setup levels for this market.')
    st.caption('Arrows: completed-candle technical setups, not executed trades. Spot SELL is bearish research, not a short order. Diamonds/crosses: saved paper entry/exit on this database only.')
    with st.expander('Past signal records', expanded=False):
        st.caption('Recomputed from loaded completed candles only; not a contemporaneously saved recommendation. First warm-up setup is excluded. Options labels describe underlying bias, not option premium.')
        if records:
            table = pd.DataFrame(records).drop(columns=['Marker price']).iloc[::-1]
            st.dataframe(table, hide_index=True, width='stretch')
            st.download_button('Signal history CSV', table.to_csv(index=False), file_name='chart-signal-history.csv',
                               mime='text/csv', icon=':material/download:', key='chart_signal_csv')
        else:
            st.info('No new BUY/SELL setup transitions in the loaded completed candles.')
    with st.expander('Closed-candle details', icon=':material/analytics:'):
        st.write(f"Technical direction: {latest.action}")
        st.write(latest.reason)
        st.dataframe([{"Close": candles[-1]["close"], "EMA 20": latest.ema_fast,
                   "EMA 50": latest.ema_slow, "RSI 14": latest.rsi,
                   "Research entry": latest.entry, "Research stop": latest.stop,
                   "Research target": latest.target}], hide_index=True, width="stretch")
    st.caption(f"{interval} completed candle · {close_time.isoformat(timespec='minutes')} · "
               f"{'USD underlying, not option premium' if product == 'Options' else 'Market quote currency'} · "
               "Technical research only, not paper approval or an exchange order.")
    if product != 'Options' and interval in ('1h', '4h'):
        render_replay(snapshot, interval, product)
    with st.expander("Research rules"):
        st.write("Chart indicators and setup markers use completed candles. Technical arrows are separate from saved paper fills. Drawings are stored in this browser per market and timeframe, not orders or trading instructions.")
        st.caption("EMA200 needs 200 closed candles. Bollinger Bands use 20 closes and two population standard deviations. Support/resistance are the prior 20-bar low/high, not predictive zones. MACD uses 12/26 EMAs and a 9-period signal. UTC-day VWAP excludes the first loaded day because its opening history may be incomplete; zero volume stays blank. Indicator warm-ups remain blank.")
        if product == "Spot":
            st.caption("Spot is buy-only research. Sell/short setups are available on Futures; no position-aware exit rule exists.")
        st.caption("Price display uses 10-second REST polling, not a tick-by-tick WebSocket stream. Signals use completed candles only; the forming candle never changes a confirmed signal. No automated orders.")


def render_replay_performance(result: dict, snapshot: dict, interval: str, product: str) -> None:
    st.markdown('#### Strategy performance')
    try:
        report = replay_performance(result, snapshot['candles'], interval)
    except (ValueError, TypeError, KeyError) as error:
        st.warning(f'Performance report unavailable: {error}')
        return
    curves = report['equity']
    st.caption(f"Historical replay only · {report['warmup_bars']} warm-up bars excluded · "
               f"{curves.index[0].isoformat()} to {curves.index[-1].isoformat()} · "
               f"{report['complete_days']} complete UTC daily returns · {report['trade_count']} trades")
    st.line_chart(curves, height=260, width='stretch', color=['#168b75', '#cc5b5b'])
    comparison = [{'Series': name,
                   'Net return %': values['net_return_pct'],
                   'Max drawdown %': values['max_drawdown_pct'],
                   'Sharpe': values['sharpe'], 'Sortino': values['sortino']}
                  for name, values in report['metrics'].items()]
    st.dataframe(pd.DataFrame(comparison), hide_index=True, width='stretch')
    st.caption(f"Return difference vs buy and hold: {report['excess_return_pp']:+.2f} percentage points · "
               f"Mean net PnL / trade: {display_number(report['expectancy'])} · "
               f"Profit factor: {display_number(report['profit_factor'])}")
    if report['complete_days'] < 30:
        st.info('Sharpe and Sortino unavailable: fewer than 30 complete UTC daily returns.')
    st.caption('Risk ratios use daily returns, 365-day annualization and a zero risk-free/target return. '
               'Undefined ratios remain blank; 30 days is a reporting minimum, not statistical certification.')
    if not report['monthly_returns_pct'].empty:
        st.markdown('##### Complete-month returns (%)')
        st.dataframe(report['monthly_returns_pct'], width='stretch')
    else:
        st.caption('Complete-month returns unavailable: no full UTC calendar month between valuations.')
    st.caption('Buy and hold is a fully allocated, unleveraged long reference on the same candles, '
               'not an allocation-matched strategy. It buys at the first post-warm-up next open, '
               'sells at the final bar open, and includes the same per-fill cost and funding assumptions. '
               'Equity uses bar-close UTC timestamps except the final liquidation at the final bar open. '
               'Futures results are synthetic, not a verified exchange contract return.')
    columns = st.columns(2)
    columns[1].download_button('Equity CSV', curves.to_csv(), file_name='maxtrade_equity.csv',
                              mime='text/csv', icon=':material/download:', key='replay_equity_csv')
    try:
        dataset = json.dumps(snapshot['candles'], sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        st.warning('Performance JSON unavailable: candle metadata contains non-finite or unsupported values.')
        return
    export = {
        'version': 'replay-performance-v1', 'execution_enabled': False,
        'selection': snapshot['selection'], 'product': product, 'interval': interval,
        'dataset_sha256': sha256(dataset.encode('utf-8')).hexdigest(),
        'settings': asdict(result['settings']), 'warmup_bars': report['warmup_bars'],
        'complete_daily_returns': report['complete_days'], 'metrics': report['metrics'],
        'trade_count': report['trade_count'], 'expectancy': report['expectancy'],
        'profit_factor': report['profit_factor'], 'excess_return_pp': report['excess_return_pp'],
        'assumptions': {'annualization_days': 365, 'risk_free_return': 0,
                        'minimum_daily_returns': 30, 'benchmark_allocation_pct': 100,
                        'final_liquidation': 'final bar open', 'forward_validation': False},
        'candles': snapshot['candles'],
        'equity': json.loads(curves.reset_index().to_json(orient='records', date_format='iso')),
        'monthly_returns_pct': json.loads(report['monthly_returns_pct'].reset_index().to_json(orient='records')),
    }
    columns[0].download_button('Performance JSON', json.dumps(export, indent=2, allow_nan=False),
                              file_name='maxtrade_performance.json', mime='application/json',
                              icon=':material/download:', key='replay_performance_json')


def render_replay(snapshot: dict, interval: str, product: str) -> None:
    with st.expander("Backtest", icon=":material/science:"):
        st.caption(f"Historical simulation · {len(snapshot['candles'])} candles · capital and PnL in market quote currency")
        columns = st.columns(2)
        cash = columns[0].number_input("Starting capital", min_value=100.0, value=10000.0, step=100.0, key="replay_cash")
        risk = columns[1].number_input("Risk per trade (%)", min_value=0.1, max_value=5.0, value=1.0, step=0.1, key="replay_risk")
        allocation = columns[0].number_input("Maximum allocation (%)", min_value=1.0, max_value=95.0, value=25.0, key="replay_allocation")
        fee = columns[1].number_input("Fee per fill (bps)", min_value=0.0, max_value=100.0, value=10.0, key="replay_fee")
        slippage = columns[0].number_input("Slippage per fill (bps)", min_value=0.0, max_value=100.0, value=5.0, key="replay_slippage")
        funding = columns[1].number_input("Funding cost / 8h (bps)", min_value=0.0, max_value=100.0, value=0.0,
                                          disabled=product == "Spot", key="replay_funding")
        settings = ReplaySettings(cash, risk, allocation, fee, slippage, funding if product == "Futures" else 0)
        signature = (snapshot["selection"], interval, product,
                 tuple((bar["time"], bar["open"], bar["high"], bar["low"], bar["close"], bar.get('volume')) for bar in snapshot["candles"]), settings)
        if st.button("Run backtest", icon=":material/play_arrow:", width="stretch", key="replay_run"):
            st.session_state.pop("replay_result", None)
            try:
                with st.spinner("Replaying candles…"):
                    result = replay(snapshot["candles"], interval, product == "Futures", settings)
                    st.session_state["replay_result"] = (signature, result)
            except (ValueError, TypeError, KeyError) as error:
                st.error(f"Simulation unavailable: {error}")
        saved = st.session_state.get("replay_result")
        if saved and saved[0] == signature:
            result = saved[1]
            st.markdown('<div class="risk-grid">' + ''.join(
                f'<div><span>{label}</span><strong>{value}</strong></div>' for label, value in [
                    ("Net return", f"{result['return_pct']:.2f}%"),
                    ("Max drawdown", f"{result['drawdown_pct']:.2f}%"),
                    ("Trades", str(len(result["trades"])))]) + '</div>', unsafe_allow_html=True)
            render_replay_performance(result, snapshot, interval, product)
            st.caption(f"Win rate: {display_number(result['win_rate'], 1)}% · Funding estimate: {display_number(result['funding'])}")
            if result["trades"].empty:
                st.info("No completed simulated trades in this snapshot.")
            else:
                ledger = result["trades"][["Tag", "EntryTime", "ExitTime", "Size", "EntryPrice", "ExitPrice",
                                           "Commission", "Funding estimate", "Net PnL"]].rename(columns={"Tag": "Direction", "Commission": "Fees + slippage"})
                st.dataframe(ledger, hide_index=True, width="stretch")
                st.download_button("Trade CSV", ledger.to_csv(index=False), file_name="maxtrade_backtest.csv",
                                   mime="text/csv", icon=":material/download:", key="replay_csv")
            st.warning("Small historical sample. Results are not a profitability forecast or live paper-trading record.")
        elif saved:
            st.caption("Previous simulation does not match this snapshot or these settings.")
        st.caption("Next-candle open entries on new setups; one unleveraged position; fixed signal stop/target. Stop is tested before target on ambiguous bars. Remaining positions are liquidated at the final bar open by the engine.")
        st.caption("Slippage is a per-fill cash cost, not a changed execution price. Funding is an entry-notional, elapsed-time cost for both directions, deducted after replay; it does not affect position sizing. These are estimates, not exchange fee or funding history.")
        st.caption("Risk sizing uses the signal close and stop distance plus fill costs. Gaps can exceed the risk budget. No liquidation model, tax, lot-size rules, or order-book fills; 50 candles are used for warm-up.")