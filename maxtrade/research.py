from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import os
import sqlite3
from pathlib import Path
from typing import Any

from requests import RequestException

from maxtrade.charts import chart_analysis
from maxtrade.coindcx import INTERVAL_MS, normalize_candles
from maxtrade.research_sources import fetch_derivatives, fetch_news


def sentiment_evidence(payload: dict[str, Any], now: datetime) -> dict[str, Any]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Research time must be timezone-aware")
    if payload.get("metadata", {}).get("error"):
        raise ValueError("Sentiment provider returned an error")
    item = payload["data"][0]
    value = int(item["value"])
    event_time = datetime.fromtimestamp(int(item["timestamp"]), timezone.utc)
    expires = event_time + timedelta(hours=24)
    if not 0 <= value <= 100 or not event_time <= now < expires:
        raise ValueError("Sentiment value or timestamp is invalid/stale")
    classification = item["value_classification"]
    if classification not in {"Extreme Fear", "Fear", "Neutral", "Greed", "Extreme Greed"}:
        raise ValueError("Unknown sentiment classification")
    return {"agent": "market-sentiment", "source": "https://api.alternative.me/fng/",
            "attribution": "Alternative.me", "attribution_url": "https://alternative.me/crypto/fear-and-greed-index/",
            "scope": "Bitcoin-focused crypto market index; not asset-specific or an execution signal",
            "value": value, "classification": classification, "event_time": event_time.isoformat(),
            "retrieved_at": now.astimezone(timezone.utc).isoformat(), "expires_at": expires.isoformat()}


def fetch_sentiment(session: Any, now: datetime | None = None) -> dict[str, Any]:
    response = session.get("https://api.alternative.me/fng/", params={"limit": 1}, timeout=12)
    response.raise_for_status()
    return sentiment_evidence(response.json(), now or datetime.now(timezone.utc))


@dataclass(frozen=True)
class MarketEvidence:
    source: str
    venue: str
    product: str
    symbol: str
    interval: str
    price_unit: str
    event_time: str
    retrieved_at: str
    expires_at: str
    action: str
    values: dict[str, float | None]
    reason: str
    completed: bool = True
    event_time_kind: str = "candle_close"


def market_evidence(candles: list[dict[str, Any]], product: str, symbol: str,
                    interval: str, now: datetime) -> MarketEvidence:
    if product not in {"Spot", "Futures", "Options"}:
        raise ValueError("Unsupported research product")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Research time must be timezone-aware")
    now = now.astimezone(timezone.utc)
    duration = INTERVAL_MS[interval]
    closed = normalize_candles(candles, interval, count=len(candles), now_ms=int(now.timestamp() * 1000))
    signal = chart_analysis(closed, interval, allow_short=product != "Spot")[-1]
    close_time = datetime.fromtimestamp((int(closed[-1]["time"]) + duration) / 1000, timezone.utc)
    expiry = close_time + timedelta(milliseconds=duration)
    if now >= expiry:
        raise ValueError("Latest completed candle is stale")
    venue = "Deribit" if product == "Options" else "CoinDCX"
    source = ("https://www.deribit.com/api/v2/public/get_tradingview_chart_data" if product == "Options" else
              "https://public.coindcx.com/market_data/candlesticks" if product == "Futures" else
              "https://api.coindcx.com/market_data/candles")
    unit = "USD underlying" if product == "Options" else symbol.rsplit("_", 1)[-1]
    return MarketEvidence(source, venue, product, symbol, interval, unit, close_time.isoformat(),
                          now.isoformat(), expiry.isoformat(), signal.action,
                          {"close": float(closed[-1]["close"]), "rsi": signal.rsi,
                           "ema20": signal.ema_fast, "ema50": signal.ema_slow,
                           "entry": signal.entry if product != "Options" else None,
                           "stop": signal.stop if product != "Options" else None,
                           "target": signal.target if product != "Options" else None}, signal.reason)


def run_market_research(client: Any, product: str, symbol: str,
                        now: datetime | None = None) -> dict[str, Any]:
    if product not in {"Spot", "Futures", "Options"}:
        raise ValueError("Unsupported research product")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Research time must be timezone-aware")
    evidence = []
    errors = []
    completed = {}
    for interval in ("1h", "4h"):
        try:
            if product == "Options":
                candles = client.underlying_candles(symbol, interval)
            elif product == "Futures":
                candles = client.futures_candles(symbol, interval)
            else:
                candles = client.spot_candles(symbol, interval)
            evidence.append(market_evidence(candles, product, symbol, interval, now))
            completed[interval] = normalize_candles(candles, interval, count=len(candles),
                                                   now_ms=int(now.timestamp() * 1000))
        except (RequestException, KeyError, TypeError, ValueError) as error:
            errors.append({"interval": interval, "reason": str(error)})
    directions = {item.action for item in evidence}
    aligned = len(evidence) == 2 and len(directions) == 1 and "NO TRADE" not in directions
    direction = evidence[0].action if aligned else "NO TRADE"
    if product == "Options":
        direction = {"LONG": "CALL BIAS", "SHORT": "PUT BIAS", "NO TRADE": "NO TRADE"}[direction]
    from maxtrade.quality import shadow_quality
    quality = None
    try:
        quality = shadow_quality(completed.get('1h', []), '1h', product != 'Spot',
                                 completed.get('4h'), '4h')
    except (KeyError, TypeError, ValueError, IndexError):
        pass
    return {"schema_version": 1, "agent": "market-technical", "product": product, "symbol": symbol,
            "quality": quality,
            "created_at": now.astimezone(timezone.utc).isoformat(),
            "expires_at": min((item.expires_at for item in evidence), default=now.isoformat()),
            "technical_bias": direction, "decision": "NO TRADE", "execution_enabled": False,
            "status": "DATA ERROR" if errors else "ALIGNED" if aligned else "NOT ALIGNED",
            "evidence": [asdict(item) for item in evidence], "errors": errors,
            "blockers": ["News and event research not connected", "Fear/greed research not connected",
                         "Derivatives/liquidity research not complete", "Portfolio risk checks not connected",
                         "Paper execution validation not complete"],
            "reason": "Technical evidence only; coordinated research and independent risk approval are incomplete."}


def manager_reports(report: dict[str, Any], *, review_pending: bool = False) -> list[dict[str, Any]]:
    groq = report.get('groq_review')
    review_key = 'groq_review' if isinstance(groq, dict) else 'ai_review'
    review_error = groq.get('error') if review_key == 'groq_review' else report.get('ai_error')
    historical = report.get('historical_shadow')
    historical_error = (historical.get('reason') if isinstance(historical, dict)
                        and historical.get('status') == 'UNAVAILABLE' else None)
    specifications = [
        ('data-quality', report.get('evidence'), report.get('errors')),
        ('technical-regime', report.get('quality'), None),
        ('news-events', report.get('news'), report.get('news_error')),
        ('sentiment', report.get('sentiment'), report.get('sentiment_error')),
        ('liquidity-derivatives', report.get('derivatives'), report.get('derivatives_error')),
        ('historical-evidence', historical, historical_error),
        ('ai-reviewer', report.get(review_key), review_error),
        ('performance-analyst', report.get('performance_shadow'), None),
    ]
    agents = []
    evidence_keys = ['evidence', 'quality', 'news', 'sentiment', 'derivatives',
                     'historical_shadow', review_key, 'performance_shadow']
    for (name, evidence, error), evidence_key in zip(specifications, evidence_keys):
        unavailable = not evidence or (isinstance(evidence, dict) and evidence.get('status') == 'UNAVAILABLE')
        pending = name == 'ai-reviewer' and review_pending and not evidence and not error
        source_blockers = evidence.get('blockers', []) if isinstance(evidence, dict) else []
        blockers = [str(error)] if error else ['Evidence unavailable'] if unavailable else list(source_blockers)
        agents.append({'agent': name, 'status': 'PENDING' if pending else 'UNAVAILABLE' if unavailable or error else 'AVAILABLE',
                       'as_of': report['created_at'], 'expires_at': report.get('expires_at'),
                       'evidence_key': evidence_key, 'blockers': [] if pending else blockers,
                       'execution_enabled': False})
    concerns = list(report.get('blockers', []))
    if any(agent['agent'] == 'ai-reviewer' and agent['status'] == 'PENDING' for agent in agents):
        concerns = [concern for concern in concerns
                    if concern != 'Azure review veto, uncertainty or unavailable']
    concerns.extend(['News feed is not a comprehensive event calendar',
                     'Derivatives context does not verify spot order-book depth',
                     'Historical and quality results are shadow evidence, not calibrated probabilities'])
    agents.append({'agent': 'challenger', 'status': 'CAUTION', 'as_of': report['created_at'],
                   'blockers': concerns, 'execution_enabled': False})
    return agents


def historical_database_path() -> Path:
    return Path(os.environ.get("MAXTRADE_HISTORICAL_DATABASE",
                              str(Path(__file__).resolve().parent.parent / "data" / "historical.sqlite3")))


def run_coordinated_research(client: Any, product: str, symbol: str) -> dict[str, Any]:
    from maxtrade.paper import coordinate

    report = run_market_research(client, product, symbol)
    report["schema_version"] = 2
    report["agent"] = "research-coordinator"
    from maxtrade.historical_features import historical_context

    try:
        report["historical_shadow"] = historical_context(historical_database_path(), symbol, datetime.now(timezone.utc))
    except (OSError, sqlite3.Error, KeyError, IndexError, TypeError, ValueError, OverflowError) as error:
        report["historical_shadow"] = {"agent": "historical-shadow", "status": "UNAVAILABLE",
                                       "mode": "SHADOW ONLY", "execution_enabled": False, "reason": str(error)}
    for name, fetcher in (("sentiment", lambda: fetch_sentiment(client.session)),
                          ("news", lambda: fetch_news(client.session)),
                          ("derivatives", lambda: fetch_derivatives(client.session, symbol))):
        report[name] = None
        try:
            report[name] = fetcher()
            report["expires_at"] = min(report["expires_at"], report[name]["expires_at"])
        except (RequestException, KeyError, IndexError, TypeError, ValueError, OverflowError) as error:
            report[f"{name}_error"] = str(error)
    risk = coordinate(report, datetime.now(timezone.utc))
    report.update(risk=risk, blockers=risk["blockers"], decision=risk["decision"],
                  reason="Evidence-backed research; manual event review and paper account risk approval required.")
    report['agent'] = 'research-manager-v1'
    report['agents'] = manager_reports(report)
    return report


def render_market_research(product: str, symbol: str) -> None:
    import json
    import sqlite3

    import streamlit as st

    from maxtrade.coindcx import CoinDCXClient
    from maxtrade.history import ScanHistory
    from maxtrade.groq_ai import add_groq_review
    from maxtrade.groq_settings import session_groq_config
    from maxtrade.options import DeribitClient
    from maxtrade.paper import PaperLedger, coordinate

    with st.expander("Market research", icon=":material/radar:", expanded=True):
        if st.button("Run market research", icon=":material/radar:", key="research_run", width="stretch"):
            st.session_state.pop("research_report", None)
            client = DeribitClient() if product == "Options" else CoinDCXClient()
            try:
                with st.spinner("Checking 1h and 4h evidence..."):
                    report = run_coordinated_research(client, product, symbol)
                    try:
                        secrets = st.secrets.to_dict()
                    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
                        secrets = {}
                    add_groq_review(report, secrets, session_config=session_groq_config())
                st.session_state["research_report"] = report
                try:
                    history = ScanHistory()
                    from maxtrade.adaptive_forecast import update_forecast
                    try:
                        update_forecast(history.path, client, report)
                    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, ArithmeticError):
                        report['forecast_scoring'] = 'Shadow forecast unavailable; market research retained.'
                    history.save_research(report)
                except (OSError, sqlite3.Error, ValueError) as error:
                    st.warning(f"Report not saved: {error}")
            finally:
                client.session.close()
        report = st.session_state.get("research_report")
        if report and (report["product"], report["symbol"]) == (product, symbol):
            expired = datetime.now(timezone.utc) >= datetime.fromisoformat(report["expires_at"])
            st.caption(f"{report['agent']} · {report['status']} · {'EXPIRED' if expired else 'Snapshot'}")
            st.write(f"Technical bias: {report['technical_bias']}")
            st.write(f"Coordinated decision: {report['decision']}")
            st.caption(f"Created {report['created_at']} · expires {report['expires_at']}")
            with st.expander("Research roles"):
                st.dataframe([{"Role": item["agent"], "Status": item["status"],
                               "Detail": "; ".join(item["blockers"])}
                              for item in manager_reports(report)], hide_index=True, width="stretch")
                st.caption("Roles are checks in this report, not independently running background workers.")
            rows = [{"Timeframe": item["interval"], "Direction": item["action"],
                     "Close": item["values"]["close"], "RSI": item["values"]["rsi"],
                     "Price unit": item["price_unit"], "Candle closed": item["event_time"],
                     "Expires": item["expires_at"], "Source": item["source"]} for item in report["evidence"]]
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
            for error in report["errors"]:
                st.warning(f"{error['interval']}: {error['reason']}")
            sentiment = report.get("sentiment")
            if sentiment:
                st.write(f"Fear & greed: {sentiment['value']}/100 · {sentiment['classification']}")
                st.caption(f"Bitcoin-focused market context · as of {sentiment['event_time']} · expires {sentiment['expires_at']}")
                st.markdown("Source: [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/)")
            elif report.get("sentiment_error"):
                st.warning(f"Sentiment unavailable: {report['sentiment_error']}")
            news = report.get("news")
            if news:
                st.write("News · CoinDesk")
                st.caption(news["scope"])
                for item in news["items"][:8]:
                    st.link_button(item["title"], item["url"], icon=":material/open_in_new:")
                    st.caption(item["event_time"])
            elif report.get("news_error"):
                st.warning(f"News unavailable: {report['news_error']}")
            derivatives = report.get("derivatives")
            if derivatives:
                st.write(f"Derivatives · {derivatives['instrument']}")
                st.dataframe([derivatives["values"]], hide_index=True, width="stretch")
                st.caption(derivatives["scope"])
                st.caption(f"OI: {derivatives['open_interest_unit']} · funding: {derivatives['funding_unit']}")
            elif report.get("derivatives_error"):
                st.warning(f"Derivatives unavailable: {report['derivatives_error']}")
            historical = report.get("historical_shadow")
            if historical:
                st.write(f"Historical shadow · {historical['status']}")
                if historical["status"] == "AVAILABLE":
                    st.caption(f"{historical['dataset']['product']} · Coinbase USD · daily · {historical['regime']}")
                    st.dataframe([historical["prior_same_regime_five_day_outcomes"]], hide_index=True, width="stretch")
                    st.caption("Descriptive historical samples, not predicted probabilities or paper-policy validation.")
                else:
                    st.caption(historical["reason"])
                    from maxtrade.historical_features import HISTORICAL_PRODUCTS, refresh_daily_history

                    if symbol in HISTORICAL_PRODUCTS and st.button(
                        "Refresh daily historical evidence", key="refresh_research_history"
                    ):
                        try:
                            with st.spinner("Validating 425 closed daily candles from Coinbase..."):
                                refresh_daily_history(historical_database_path(), symbol, datetime.now(timezone.utc))
                            st.success("Daily history verified on this host. Run market research again to use it.")
                        except (RequestException, OSError, sqlite3.Error, KeyError, TypeError, ValueError, ArithmeticError):
                            st.warning("Daily history could not be verified. The existing research report is unchanged.")
            groq = report.get('groq_review')
            if groq:
                st.markdown('**Groq evidence review · research only**')
                if groq['status'] == 'AVAILABLE':
                    st.caption(f"{groq['model']} · {groq['verdict']} · not a trade approval")
                    st.text(groq['summary'])
                    for concern in groq['concerns']:
                        st.text(f'Concern: {concern}')
                else:
                    st.warning(groq['error'])
            forecast = report.get('adaptive_forecast')
            if forecast:
                st.markdown('**4-hour directional forecast · shadow only**')
                start = datetime.fromtimestamp(forecast['start_ms'] / 1000, timezone.utc)
                end = datetime.fromtimestamp(forecast['end_ms'] / 1000, timezone.utc)
                st.caption(f"{start:%d %b %H:%M}–{end:%d %b %H:%M} UTC · {forecast['training_samples']} training windows")
                if forecast['probability_up'] is None:
                    st.info('Collecting outcomes. No model forecast until there is enough scored data.')
                else:
                    st.write(f"Up score: {forecast['probability_up']:.1%} (uncalibrated; not a trade signal)")
                if all(forecast['source_coverage'].values()):
                    st.caption('All four data checks available at issue time.')
                else:
                    missing = ', '.join(key for key, present in forecast['source_coverage'].items() if not present)
                    st.caption(f'Data unavailable at issue time: {missing}.')
            if report.get('forecast_scoring'):
                st.caption(report['forecast_scoring'])
            st.write("Paper risk review")
            reviewed = st.checkbox("News and event risks reviewed", value=False, key=f"review_{report['created_at']}")
            try:
                ledger = PaperLedger()
                now = datetime.now(timezone.utc)
                risk = coordinate(report, now, reviewed, ledger.account(now))
                st.write(f"Paper decision: {risk['decision']}")
                if st.button("Queue paper entry", icon=":material/add_chart:", disabled=not risk["approved"], key="paper_submit"):
                    ledger.submit(report, datetime.now(timezone.utc), reviewed)
                    st.success("Simulated entry queued; no exchange order sent.")
            except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
                st.warning(f"Paper risk unavailable: {error}")
                risk = {"blockers": report["blockers"]}
            for blocker in risk["blockers"]:
                st.write(f"- {blocker}")
            st.download_button("Research JSON", data=json.dumps(report, indent=2, allow_nan=False),
                               file_name="maxtrade_research.json", mime="application/json",
                               icon=":material/download:", key="research_download")
        else:
            st.caption("No matching research report.")


def render_worker_diagnostics(status: dict | None, reports: list[dict], now: datetime) -> None:
    import streamlit as st

    st.markdown('#### Worker and Azure diagnostics')
    if not status:
        st.warning('Worker: no completed cycle on this database.')
    else:
        st.caption(f"Last cycle: {status['finished_at']} · mode: {status['mode']} · failures: {status['failures']}")
        try:
            age = (now - datetime.fromisoformat(status['finished_at'])).total_seconds()
        except (ValueError, TypeError):
            age = -1
        if age < 0:
            st.warning('Worker: invalid or future-dated heartbeat; health unverified.')
        elif age > 1800:
            st.warning('Worker: stale heartbeat. No completed worker cycle in the last 30 minutes.')
        elif status['failures']:
            st.warning('Worker: recent cycle completed with failures; inspect saved review errors and backend logs.')
        else:
            st.success('Worker: recent cycle completed without reported failures.')
        if status['mode'] != 'watch':
            st.warning('Always-on worker unverified: the last cycle was one-shot, not supervised watch mode.')
        else:
            st.caption('Watch-mode heartbeat records the last completed cycle, not current process liveness.')
    if not reports:
        st.info('Azure: no saved autonomous assessment on this database.')
    for report in reports:
        st.write(f"{report['symbol']} · assessed {report['created_at']}")
        agents = report.get('agents', [])
        if agents:
            rows = [{'Agent': item['agent'], 'Status': item['status'],
                     'Blockers': '; '.join(item['blockers'])} for item in agents]
            st.dataframe(rows, hide_index=True, width='stretch')
        if report.get('ai_error'):
            st.warning(f"Azure unavailable: {report['ai_error']}")
        elif report.get('ai_mode') != 'Azure-assisted':
            st.info('Azure not requested: this assessment used Deterministic mode.')
        elif not report.get('ai_review'):
            st.warning('Azure unavailable: no structured review saved for this assessment.')
        else:
            review = report['ai_review']
            provider = review.get('provider', 'Azure')
            st.caption(f"Provider: {provider} · model: {review.get('deployment', 'unknown')}"
                       f" · fallback: {bool(review.get('fallback'))} · shadow: {bool(review.get('shadow_only'))}")
            verdict = review['verdict']
            concerns = review['concerns']
            if verdict == 'CLEAR' and not concerns and not review.get('shadow_only'):
                st.success('Azure: CLEAR, no additional concerns. Other evidence and risk gates still apply.')
            else:
                st.warning(f'Azure: {verdict} · new entries blocked by this review.')
            st.text(review['summary'])
            for concern in concerns:
                st.text(f'Concern: {concern}')


def render_paper_positions() -> None:
    import sqlite3
    import pandas as pd
    import streamlit as st
    from maxtrade.paper import PaperLedger
    from maxtrade.presentation import display_number

    st.markdown('#### PAPER Positions')
    st.html('''<style>
        [class*="st-key-position_levels_"] [data-testid="stHorizontalBlock"] {flex-wrap:nowrap !important;gap:.5rem;}
        [class*="st-key-position_levels_"] [data-testid="stColumn"] {min-width:0 !important;flex:1 1 0 !important;}
        [class*="st-key-position_levels_"] [data-testid="stMetricValue"] {font-size:16px;}
        [class*="st-key-position_levels_"] p {font-size:12px;}
        </style>''')
    st.caption('Simulated USDT spot trades. Realized P&L includes modeled costs; no live orders or unrealized valuation.')
    if st.button('', icon=':material/refresh:', help='Refresh saved positions', key='positions_refresh'):
        st.rerun()
    try:
        positions = PaperLedger().positions()
        view = st.radio('Position status', ['Active', 'Closed', 'Cancelled'], horizontal=True,
                        key='positions_status', label_visibility='collapsed', width='stretch')
        states = {'Active': {'OPEN', 'PENDING'}, 'Closed': {'CLOSED'}, 'Cancelled': {'CANCELLED'}}
        selected = [row for row in positions if row['state'] in states[view]]
        if not selected:
            st.info(f'No {view.lower()} paper positions.')
        for row in selected:
            with st.expander(f"#{row['id']} · {row['symbol']} · {row['state']}", expanded=view == 'Active'):
                with st.container(key=f"position_levels_{row['id']}"):
                    levels = st.columns(3)
                for column, label, field in zip(levels, ['Entry', 'Stop loss', 'Take profit'], ['entry', 'stop', 'target']):
                    column.metric(label, display_number(row.get(field), 2))
                st.caption(f"Quantity {display_number(row.get('quantity'))} · Submitted {row.get('submitted_at') or 'N/A'}")
                if row['state'] == 'PENDING':
                    st.caption('Pending simulation; not a filled position.')
                if row['state'] == 'CLOSED':
                    st.metric('Realized net P&L (USDT)', display_number(row.get('pnl'), 2))
                    st.caption(f"Exit {display_number(row.get('exit'), 2)} · Closed {row.get('closed_at') or 'N/A'}")
                st.caption(str(row.get('reason') or ''))
        if positions:
            st.download_button('All PAPER records CSV', pd.DataFrame(positions).to_csv(index=False),
                               file_name='paper-positions.csv', mime='text/csv', icon=':material/download:',
                               key='positions_csv')
    except (OSError, sqlite3.Error, ValueError) as error:
        st.warning(f'Paper positions unavailable: {error}')


def render_paper_account() -> None:
    import sqlite3
    import streamlit as st
    from maxtrade.paper import PaperLedger

    st.markdown("#### Paper account")
    try:
        ledger = PaperLedger()
        account = ledger.account(datetime.now(timezone.utc))
        enabled = ledger.automation_enabled()
        st.write(f"Autonomous paper mode: {'RUNNING POLICY' if enabled else 'PAUSED'}")
        actions = st.columns(2)
        if actions[0].button("Pause paper automation" if enabled else "Start paper automation",
                     icon=":material/pause:" if enabled else ":material/play_arrow:", key="paper_automation", width="stretch"):
            ledger.set_automation(not enabled)
            st.rerun()
        if actions[1].button("Run research cycle", icon=":material/radar:", key="paper_cycle", disabled=not enabled, width="stretch"):
            from maxtrade.worker import run_once
            from maxtrade.settings import azure_openai_config, telegram_config
            configuration = None
            try:
                secrets = st.secrets.to_dict()
            except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
                secrets = {}
            if ledger.ai_mode() == 'Azure-assisted':
                configuration = azure_openai_config(secrets=secrets)
            try:
                notifications = telegram_config(secrets=secrets)
            except ValueError:
                st.warning('Telegram configuration invalid; paper research will continue without delivery.')
                notifications = None
            with st.spinner("Researching BTC and ETH; checking paper risk and positions..."):
                failures = run_once(ledger.path, ["B-BTC_USDT", "B-ETH_USDT"], ai_config=configuration,
                                    notification_config=notifications)
            if failures:
                st.warning(f"Cycle finished with {failures} provider/reconciliation failures. Check worker logs.")
            else:
                st.success("Cycle completed; only eligible paper decisions are queued.")
        st.caption("BTC/ETH USDT spot · no human approval · headline coverage is not comprehensive event clearance · unattended cycles require a running backend worker")
        with st.form("paper_settings"):
            capital = st.number_input("Paper capital (USDT)", min_value=100.0, max_value=1_000_000.0,
                                      value=float(account["capital"]), disabled=bool(ledger.positions()))
            kill = st.checkbox("Paper kill switch", value=bool(account["kill_switch"]))
            if st.form_submit_button("Save paper limits", icon=":material/save:"):
                ledger.settings(capital, kill)
                account = ledger.account(datetime.now(timezone.utc))
                st.success("Paper limits saved.")
        st.caption("USDT spot only · 1% risk · 25% allocation cap · 3% realized daily-loss veto · 10 bps fees per side · 5 bps slippage per side")
        st.metric("Realized paper equity (USDT)", f"{account['equity']:,.2f}")
        performance = ledger.performance()
        metrics = st.columns(3)
        metrics[0].metric("Net paper win rate", f"{performance['win_rate_pct']:.1f}%" if performance['closed'] else "No closed trades")
        metrics[1].metric("Closed paper trades", performance['closed'])
        metrics[2].metric("Net paper P&L (USDT)", f"{performance['net_pnl']:,.2f}")
        averages = st.columns(3)
        for column, label, field in zip(averages, ('Average net win (USDT)', 'Average net loss (USDT)',
                                                 'Net expectancy / trade (USDT)'),
                                        ('average_win', 'average_loss', 'expectancy')):
            value = performance[field]
            column.metric(label, f'{value:,.2f}' if value is not None else 'N/A')
        st.caption(f"Realized max drawdown: {performance['max_drawdown_pct']:.2f}% · profit factor: "
                   + (f"{performance['profit_factor']:.2f}" if performance['profit_factor'] is not None else "N/A (no gross losses)"))
        if performance['daily']:
            import pandas as pd
            daily = pd.DataFrame(performance['daily'])
            st.dataframe(daily, hide_index=True, width="stretch")
            st.download_button("Paper daily results CSV", daily.to_csv(index=False).encode(),
                               file_name="paper_daily.csv", mime="text/csv", icon=":material/download:")
        st.caption("Win = closed trade with positive net P&L after modeled fees/slippage. Breakeven counts as non-win; pending/open/cancelled excluded. Signal target accuracy is separate. No profitability guarantee.")
        positions = ledger.positions()
        if positions:
            columns = ("id", "symbol", "state", "submitted_at", "opened_at", "closed_at", "entry", "stop", "target", "exit", "quantity", "pnl", "reason")
            st.dataframe([{key: row[key] for key in columns} for row in positions], hide_index=True, width="stretch")
            import pandas as pd
            st.download_button('Paper trade records CSV', pd.DataFrame(positions).to_csv(index=False),
                               file_name='paper-trade-records.csv', mime='text/csv', icon=':material/download:',
                               key='paper_records_csv')
        from maxtrade.history import ScanHistory
        status = ScanHistory(ledger.path).worker_status()
        if not enabled:
            st.warning('New paper entries blocked: automation is paused.')
        if account['kill_switch']:
            st.warning('New paper entries blocked: paper kill switch is on.')
        if account['occupied']:
            st.info('New paper entries blocked: an existing pending/open position occupies the single position slot.')
        latest_reports = {}
        for saved in ScanHistory(ledger.path).recent_research():
            report = saved['report']
            if report.get('paper_policy') == 'autonomous-paper-v1':
                latest_reports.setdefault(report['symbol'], report)
        if latest_reports:
            st.write('Latest autonomous decisions')
            st.dataframe([{'Market': symbol, 'Assessed': report['created_at'],
                           'Decision': report['decision'], 'Blockers': '; '.join(report['blockers'])}
                          for symbol, report in latest_reports.items()], hide_index=True, width='stretch')
        render_worker_diagnostics(status, list(latest_reports.values()), datetime.now(timezone.utc))
        rejections = ScanHistory(ledger.path).rejection_summary()
        if rejections:
            with st.expander('Paper rejection history'):
                import pandas as pd
                dates = sorted({item['Date (UTC)'] for item in rejections}, reverse=True)
                selected = st.selectbox('Assessment date (UTC)', dates, key='paper_rejection_date')
                table = pd.DataFrame([item for item in rejections if item['Date (UTC)'] == selected])
                st.dataframe(table, hide_index=True, width='stretch')
                st.caption('Saved autonomous NO TRADE assessments only. One assessment can have multiple reasons; counts are not missed trades.')
                st.download_button('Rejection history CSV', pd.DataFrame(rejections).to_csv(index=False),
                                   file_name='paper-rejections.csv', mime='text/csv', icon=':material/download:',
                                   key='paper_rejection_csv')
        if st.button("Reconcile paper positions", icon=":material/sync:"):
            from maxtrade.coindcx import CoinDCXClient

            client = CoinDCXClient()
            try:
                for symbol in {row["symbol"] for row in positions if row["state"] in {"PENDING", "OPEN"}}:
                    ledger.reconcile(symbol, client.spot_candles(symbol, "1h"), datetime.now(timezone.utc))
                st.rerun()
            finally:
                client.session.close()
        st.caption("Snapshot simulation: fresh evidence at submission, immediately next hourly open, no fresh recommendation at fill. Autonomous mode waives human review, not evidence/risk checks. Completed 1h bars reconstruct fills. Kill switch cancels pending entries, not open positions. Equity excludes unrealized P&L. Local/cloud SQLite needs durable storage and backups.")
    except (OSError, sqlite3.Error, ValueError, RequestException) as error:
        st.warning(f"Paper account unavailable: {error}")