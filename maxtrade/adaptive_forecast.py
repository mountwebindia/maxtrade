"""Prospective, research-only BTC/ETH directional forecasts and outcome tracking."""
from contextlib import closing
from datetime import datetime, timezone
from math import isfinite
import json
from pathlib import Path
import re
import sqlite3

from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


HOUR = 3_600_000
HORIZON = 4 * HOUR
MIN_TRAIN = 60
TRAIN_LIMIT = 600
VERSION = 'spot-4h-shadow-v1'
PAIRS = ('B-BTC_USDT', 'B-ETH_USDT')


def utc_ms(value: datetime | str) -> int:
    value = datetime.fromisoformat(value) if isinstance(value, str) else value
    if value.utcoffset() is None:
        raise ValueError('Forecast times must be timezone-aware')
    return int(value.timestamp() * 1000)


def number(value, lower, upper):
    n = float(value)
    if not isfinite(n) or not lower <= n <= upper:
        raise ValueError('Forecast feature is out of bounds')
    return n


def fresh(item, asof, *, event=True):
    try:
        retrieved = utc_ms(item['retrieved_at'])
        return ((not event or utc_ms(item['event_time']) <= retrieved)
                and retrieved <= asof < utc_ms(item['expires_at']))
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return False


def snapshot(report, now):
    """Only inputs already observed before this forecast may enter the model."""
    asof = utc_ms(now)
    if report.get('product') != 'Spot' or report.get('symbol') not in PAIRS:
        return None
    if not 0 <= asof - utc_ms(report['created_at']) < HOUR:
        return None
    pair = report['symbol']
    technical = {item['interval']: item for item in report.get('evidence', [])
                 if item.get('symbol') == pair and item.get('product') == 'Spot'
                 and item.get('completed') is True and fresh(item, asof)}
    if not all(interval in technical for interval in ('1h', '4h')):
        return None
    features = []
    for interval in ('1h', '4h'):
        values = technical[interval]['values']
        features.extend((number(values['rsi'], 0, 100) / 100,
                         number(float(values['ema20']) / float(values['ema50']) - 1, -1, 10)))

    fear = report.get('sentiment')
    news = report.get('news')
    deriv = report.get('derivatives')
    available = {'technical': True, 'sentiment': fresh(fear, asof),
                 'news': fresh(news, asof, event=False), 'derivatives': fresh(deriv, asof)}
    fear_value = number(fear['value'], 0, 100) / 100 if available['sentiment'] else 0.5
    currency = pair.split('-')[1].split('_')[0]
    pattern = r'\b(bitcoin|btc)\b' if currency == 'BTC' else r'\b(ethereum|ether|eth)\b'
    headlines = []
    if available['news']:
        headlines = [item for item in news.get('items', [])
                     if 0 <= asof - utc_ms(item['event_time']) <= 24 * HOUR
                     and utc_ms(item['event_time']) <= utc_ms(news['retrieved_at'])]
        available['news'] = bool(headlines)
    mentions = sum(bool(re.search(pattern, item['title'], re.I)) for item in headlines)
    if available['derivatives'] and deriv.get('instrument') != f'{currency}-PERPETUAL':
        available['derivatives'] = False
    funding = number(deriv['values']['funding_8h'], -1, 1) if available['derivatives'] else 0.0
    spread = number(deriv['values']['spread_percent'], 0, 200) if available['derivatives'] else 0.0
    features.extend((fear_value, float(min(len(headlines), 20)), float(min(mentions, 20)),
                     funding, spread, float(available['sentiment']), float(available['news']),
                     float(available['derivatives'])))
    return features, available


class ForecastLedger:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('''CREATE TABLE IF NOT EXISTS adaptive_forecasts (
            version TEXT, symbol TEXT, issued_ms INTEGER, start_ms INTEGER, end_ms INTEGER,
            features TEXT, coverage TEXT, probability REAL, baseline REAL, training_samples INTEGER,
            outcome INTEGER, scored_ms INTEGER,
            PRIMARY KEY(version, symbol, start_ms))''')
        return db

    def issue(self, report, now):
        captured = snapshot(report, now)
        if captured is None:
            return None
        features, available = captured
        issued = utc_ms(now)
        start = (issued // HOUR + 1) * HOUR
        symbol = report['symbol']
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('''SELECT * FROM adaptive_forecasts WHERE version=? AND symbol=?
                AND end_ms>? ORDER BY start_ms DESC LIMIT 1''', (VERSION, symbol, start)).fetchone()
            if existing:
                return self.public(existing, created=False)
            train = db.execute('''SELECT features,outcome FROM adaptive_forecasts
                WHERE version=? AND symbol=? AND outcome IS NOT NULL AND end_ms<=? AND scored_ms<=?
                ORDER BY start_ms DESC LIMIT ?''', (VERSION, symbol, issued, issued, TRAIN_LIMIT)).fetchall()
            labels = [row['outcome'] for row in train]
            forecast = baseline = None
            if len(labels) >= MIN_TRAIN and min(labels.count(0), labels.count(1)) >= 10:
                model = make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=400))
                model.fit([json.loads(row['features']) for row in train], labels)
                forecast = float(model.predict_proba([features])[0, 1])
                baseline = sum(labels) / len(labels)
            db.execute('''INSERT INTO adaptive_forecasts VALUES (?,?,?,?,?,?,?,?,?,?,NULL,NULL)''',
                       (VERSION, symbol, issued, start, start + HORIZON, json.dumps(features),
                        json.dumps(available), forecast, baseline, len(labels)))
            row = db.execute('''SELECT * FROM adaptive_forecasts WHERE version=? AND symbol=? AND start_ms=?''',
                             (VERSION, symbol, start)).fetchone()
        return self.public(row, created=True)

    @staticmethod
    def public(row, created):
        return {'version': row['version'], 'symbol': row['symbol'], 'issued_ms': row['issued_ms'],
                'start_ms': row['start_ms'], 'end_ms': row['end_ms'], 'created': created,
                'source_coverage': json.loads(row['coverage']), 'probability_up': row['probability'],
                'training_samples': row['training_samples'], 'execution_enabled': False}

    def pending(self, symbol, now):
        with closing(self.connect()) as db:
            return db.execute('''SELECT 1 FROM adaptive_forecasts WHERE version=? AND symbol=?
                AND outcome IS NULL AND end_ms<=? AND start_ms>=? LIMIT 1''',
                (VERSION, symbol, utc_ms(now), utc_ms(now) - 119 * HOUR)).fetchone() is not None

    def score(self, symbol, candles, now):
        asof = utc_ms(now)
        complete = {}
        duplicate = set()
        for bar in candles:
            try:
                time = int(bar['time'])
                if time % HOUR or time + HOUR > asof:
                    continue
                if time in complete:
                    duplicate.add(time)
                complete[time] = number(bar['open'], 1e-12, 1e12), number(bar['close'], 1e-12, 1e12)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        with closing(self.connect()) as db, db:
            rows = db.execute('''SELECT start_ms,end_ms FROM adaptive_forecasts WHERE
                version=? AND symbol=? AND outcome IS NULL AND end_ms<=?''', (VERSION, symbol, asof)).fetchall()
            scored = 0
            for row in rows:
                times = range(row['start_ms'], row['end_ms'], HOUR)
                if any(time not in complete or time in duplicate for time in times):
                    continue
                outcome = int(complete[times[-1]][1] > complete[times[0]][0])
                scored += db.execute('''UPDATE adaptive_forecasts SET outcome=?,scored_ms=?
                    WHERE version=? AND symbol=? AND start_ms=? AND outcome IS NULL''',
                    (outcome, asof, VERSION, symbol, row['start_ms'])).rowcount
        return scored

    def metrics(self, symbol, now):
        cutoff = utc_ms(now)
        with closing(self.connect()) as db:
            rows = db.execute('''SELECT probability,baseline,end_ms,
                CASE WHEN scored_ms<=? THEN outcome END AS outcome FROM adaptive_forecasts
                WHERE version=? AND symbol=? AND issued_ms<=?''',
                (cutoff, VERSION, symbol, cutoff)).fetchall()
        matured = [row for row in rows if row['outcome'] is not None]
        paired = [row for row in matured if row['probability'] is not None]
        out = {'recorded': len(rows), 'scored': len(matured), 'evaluated': len(paired),
               'pending': sum(row['end_ms'] > cutoff for row in rows),
               'mature_unscored': sum(row['end_ms'] <= cutoff and row['outcome'] is None for row in rows)}
        for key, field in [('model', 'probability'), ('baseline', 'baseline')]:
            n = len(paired)
            out[f'{key}_accuracy'] = (sum((row[field] >= 0.5) == row['outcome']
                                          for row in paired) / n if n else None)
            out[f'{key}_brier'] = (sum((row[field] - row['outcome']) ** 2
                                       for row in paired) / n if n else None)
        return out


def update_forecast(path, client, report):
    if report.get('product') != 'Spot' or report.get('symbol') not in PAIRS:
        return
    ledger = ForecastLedger(path)
    now = datetime.now(timezone.utc)
    if ledger.pending(report['symbol'], now):
        try:
            candles = client.spot_candles(report['symbol'], '1h', count=120)
            ledger.score(report['symbol'], candles, datetime.now(timezone.utc))
        except (OSError, ValueError):
            report['forecast_scoring'] = 'Outcome feed unavailable; unscored rows retained.'
    forecast = ledger.issue(report, datetime.now(timezone.utc))
    if forecast:
        report['adaptive_forecast'] = forecast



def render_forecast_history(path):
    import streamlit as st

    st.markdown('#### Shadow forecast scorecard')
    st.caption('BTC/ETH spot, four-hour direction. Scored after all four hourly candles close; '
               'not trading accuracy. Candidate and historical prior are scored on the same forecasts.')
    ledger = ForecastLedger(path)
    now = datetime.now(timezone.utc)
    rows = []
    for pair in PAIRS:
        m = ledger.metrics(pair, now)
        rows.append({'Market': pair, 'Recorded': m['recorded'], 'Scored': m['scored'],
                     'Model samples': m['evaluated'], 'Pending': m['pending'],
                     'Mature data gaps': m['mature_unscored'],
                     'Model accuracy': f"{m['model_accuracy']:.1%}" if m['evaluated'] else None,
                     'Baseline accuracy': f"{m['baseline_accuracy']:.1%}" if m['evaluated'] else None,
                     'Model Brier': m['model_brier'], 'Baseline Brier': m['baseline_brier']})
    st.dataframe(rows, hide_index=True, width='stretch')
    st.caption('Warm-up needs 60 scored windows per market and at least 10 outcomes in each class. '
               'Model outputs are not calibrated; paper and live execution do not use them.')
