"""Private manual CoinDCX options snapshots; no automated market data access."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import io
import re

COINDCX_CHAINS = {"BTC": "https://coindcx.com/options/btc", "ETH": "https://coindcx.com/options/eth"}
COLUMNS = ("expiry", "strike", "side", "bid", "ask", "mark", "ltp", "iv_pct", "oi", "volume_24h")
MAX_BYTES = 32_768
MAX_ROWS = 150
OPTIONAL = {"bid", "ask", "mark", "ltp", "iv_pct", "oi", "volume_24h"}


def parse_snapshot(raw: str) -> list[dict[str, str]]:
    if not raw or len(raw.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Paste an options snapshot of 32 KB or less.")
    try:
        reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")), strict=True)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError("Use the exact header shown above the form.")
        parsed = []
        seen = set()
        for index, row in enumerate(reader, start=1):
            if index > MAX_ROWS:
                raise ValueError("Paste at most 150 contract rows at a time.")
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Line {index + 1}: wrong number of columns.")
            row = {key: value.strip() for key, value in row.items()}
            try:
                expiry = row["expiry"]
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expiry):
                    raise ValueError()
                datetime.strptime(expiry, "%Y-%m-%d")
                side = row["side"].upper()
                if side not in {"CALL", "PUT", "C", "P"}:
                    raise ValueError()
                side = "CALL" if side in {"CALL", "C"} else "PUT"
                amounts = {}
                for field in ("strike", *COLUMNS[3:]):
                    value = row[field]
                    if field in OPTIONAL and value in {"", "-", "--", "—"}:
                        amounts[field] = None
                    else:
                        if not re.fullmatch(r"\d{1,16}(?:\.\d{1,10})?", value):
                            raise ValueError()
                        amounts[field] = Decimal(value)
                if not amounts["strike"]:
                    raise ValueError()
                if amounts["bid"] is not None and amounts["ask"] is not None and amounts["bid"] > amounts["ask"]:
                    raise ValueError()
                identity = (expiry, amounts["strike"], side)
                if identity in seen:
                    raise ValueError()
                seen.add(identity)
            except (ValueError, InvalidOperation):
                raise ValueError(f"Line {index + 1}: invalid expiry, strike, side or quote, or duplicate contract.") from None
            parsed.append({"expiry": expiry, "side": side, **{
                key: format(value, "f") if value is not None else "—" for key, value in amounts.items()
            }})
    except csv.Error:
        raise ValueError("The pasted CSV is malformed.") from None
    if not parsed:
        raise ValueError("Paste at least one contract below the header.")
    return sorted(parsed, key=lambda row: (row["expiry"], Decimal(row["strike"]), row["side"]))


def parse_observed_at(raw: str, now: datetime) -> datetime:
    try:
        value = datetime.fromisoformat(raw.strip())
        if value.tzinfo is None or value > now + timedelta(seconds=5):
            raise ValueError()
        return value.astimezone(timezone.utc)
    except ValueError:
        raise ValueError("Enter the quote time in ISO format with timezone; do not enter a future time.") from None


def render_coindcx_options(key: str) -> None:
    import streamlit as st

    st.subheader("CoinDCX Options")
    asset = st.radio("Underlying", ["BTC", "ETH"], index=1, horizontal=True, key=f"coindcx_asset_{key}")
    st.link_button(f"Open CoinDCX {asset} option chain", COINDCX_CHAINS[asset])
    st.info("Manual snapshot only. No live feed, automatic refresh, trade signals, alerts, or orders.")
    st.caption("For private review, paste only option quotes you are allowed to use. "
               "Do not paste an API key, account data or credentials. This view does not save the snapshot.")
    st.code(",".join(COLUMNS), language=None)
    st.caption("Expiry: YYYY-MM-DD. Side: CALL or PUT. Use numbers as quoted (no K/M, commas or % signs). "
               "Leave unavailable quote fields blank. Prices are CoinDCX option quotes in USDT.")
    with st.form(f"coindcx_options_manual_{key}_{asset}", clear_on_submit=True):
        stamp = st.text_input("Time you observed the quotes", placeholder="YYYY-MM-DDTHH:MM:SS+05:30")
        raw = st.text_area("CoinDCX option rows (CSV)", max_chars=MAX_BYTES, height=150)
        submit = st.form_submit_button("View snapshot")
    if not submit:
        return
    try:
        now = datetime.now(timezone.utc)
        observed = parse_observed_at(stamp, now)
        rows = parse_snapshot(raw)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.caption(f"CoinDCX {asset} · manually entered, not independently verified · observed {observed:%Y-%m-%d %H:%M:%S UTC}")
    if now - observed > timedelta(minutes=5):
        st.warning("Snapshot is stale (over five minutes old). Check current quotes on CoinDCX.")
    st.dataframe(rows, column_order=list(COLUMNS), hide_index=True, width="stretch")
