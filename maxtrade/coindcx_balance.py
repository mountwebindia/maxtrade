"""A one-shot, read-only CoinDCX account balance lookup."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import re
import time

import requests

BALANCES_URL = "https://api.coindcx.com/exchange/v1/users/balances"


class BalanceLookupError(RuntimeError):
    """A user-facing error that never contains credentials or raw responses."""


def fetch_balances(api_key: str, api_secret: str) -> list[dict[str, str]]:
    key, secret = api_key.strip(), api_secret.strip()
    if not all(re.fullmatch(r"[!-~]{1,512}", field) for field in (key, secret)):
        raise BalanceLookupError("Enter a valid CoinDCX API key and secret.")
    body = json.dumps({"timestamp": time.time_ns() // 1_000_000},
                      separators=(",", ":")).encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    try:
        response = requests.post(
            BALANCES_URL,
            data=body,
            headers={"Content-Type": "application/json", "X-AUTH-APIKEY": key,
                     "X-AUTH-SIGNATURE": signature},
            timeout=(4, 10),
            allow_redirects=False,
        )
    except requests.RequestException:
        raise BalanceLookupError("CoinDCX could not be reached. Try again.") from None

    if response.status_code in (400, 401, 403):
        raise BalanceLookupError("CoinDCX rejected the request. Check the key, permissions and allowed server IP.")
    if response.status_code == 429:
        raise BalanceLookupError("CoinDCX rate-limited the request. Wait and try again.")
    if response.status_code != 200:
        raise BalanceLookupError("CoinDCX did not return a balance snapshot.")
    try:
        payload = response.json(parse_float=Decimal)
        if not isinstance(payload, list) or len(payload) > 2000:
            raise ValueError()
        result = []
        seen = set()
        for row in payload:
            if not isinstance(row, dict):
                raise ValueError()
            currency = row["currency"]
            if not isinstance(currency, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", currency):
                raise ValueError()
            currency = currency.upper()
            if currency in seen:
                raise ValueError()
            seen.add(currency)
            balances = []
            for field in ("balance", "locked_balance"):
                raw = str(row[field])
                if len(raw) > 80:
                    raise ValueError()
                amount = Decimal(raw)
                if not amount.is_finite() or abs(amount.as_tuple().exponent) > 40:
                    raise ValueError()
                balances.append(amount)
            if any(balances):
                result.append({"Currency": currency, "Balance": format(balances[0], "f"),
                               "Locked": format(balances[1], "f")})
        return sorted(result, key=lambda row: row["Currency"])
    except (KeyError, TypeError, ValueError, InvalidOperation):
        raise BalanceLookupError("CoinDCX returned an unrecognized balance response.") from None


def render_balance_lookup() -> None:
    import streamlit as st

    st.caption("One-time CoinDCX account balance check. This is not the PAPER ledger "
               "or an Options Wallet lookup. The Options scanner still uses Deribit.")
    st.caption("Use a read-only key. CoinDCX requires the server's approved outbound IP. "
               "The app cannot verify key permissions, but this form calls only the balances endpoint. "
               "Your key and secret are cleared on submit and are not saved by MaxTrade.")
    with st.form("coindcx_readonly_balance", clear_on_submit=True):
        key = st.text_input("CoinDCX API key", type="password", max_chars=512)
        secret = st.text_input("CoinDCX API secret", type="password", max_chars=512)
        permitted = st.checkbox("I created this key with read-only permissions")
        submit = st.form_submit_button("Check CoinDCX balance")
    if not submit:
        return
    if not permitted:
        st.warning("Use and confirm a read-only CoinDCX key before checking the balance.")
        return
    try:
        balances = fetch_balances(key, secret)
    except BalanceLookupError as error:
        st.error(str(error))
        return
    st.caption("CoinDCX balance snapshot · " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"))
    if balances:
        st.dataframe(balances, hide_index=True, width="stretch")
    else:
        st.info("No nonzero balances returned by CoinDCX.")
