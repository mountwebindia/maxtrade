# MaxTrade
## Indian Equity Research

**Chart > Indian markets > Market charts** opens a Nifty 50 daily candlestick chart without uploading a CSV. Nifty Bank and Sensex presets, NSE/BSE company or symbol search, EMA20/50, directional markers and signal CSV are available. The timeframe selector offers **1 minute, 5 minutes, 15 minutes, 30 minutes, 1 hour and Daily**. History ranges are 5 days for 1m; 5 days/1 month for 5m; 1 month/60 days for 15m and 30m; 3 months/6 months/1 year for 1h; and 6 months/1 year/2 years for daily. Yahoo Finance through `yfinance` is delayed, best-effort data, not a licensed live exchange feed or guaranteed all-symbol coverage. Equity lookup is exchange-filtered; metadata must verify INR, exchange and instrument type. Provider coverage for BSE equities is currently limited and may contain too few candles; fewer than 50 completed bars blocks chart signals rather than substituting NSE prices. Provider failures show an unavailable state with refresh, not another symbol's old chart. Use this feed only where its terms permit; no paid provider or private credentials are enabled.

Market charts use adjusted OHLC. Intraday timestamps retain Asia/Kolkata candle-start times and align to the regular 09:15-15:30 session. Only completed weekday candles, with a further 15-minute eligibility allowance, enter analysis; daily candles become eligible at 15:45. Final intraday candles may be shorter at session close. The 30-minute feed aggregates complete, session-aligned 15-minute constituents rather than relabelling the provider's differently aligned 30-minute bars. Special sessions are unsupported. Provider session gaps are not filled and are not independently certified against every exchange holiday; index volume may be zero or absent and is not a signal input. Latest candle and fetch time are shown separately. Daily data older than seven calendar days suppresses latest direction and Entry/SL/TP. Intraday freshness uses delayed regular-session time and a two-candle tolerance, accounting for weekends but not weekday holidays or special sessions. Past signals remain historical. Signal exports identify the selected timeframe. Index levels are points and equity levels INR. Neither is an option premium. This view does not feed the cash-equity replay.

**CSV research** retains the separate daily, long-only, single-stock NSE replay. Import a UTF-8 CSV with `date,open,high,low,close,volume`; dates must be ascending unique NSE session dates (`YYYY-MM-DD`). Include 52–5,000 completed sessions, at most 5 MB. An optional `symbol` column must match the selected NSE symbol. Enter the actual data source and attest consistent split/bonus-adjusted OHLC with compatible volume. Imports reject missing trading sessions, unfinished/future candles, non-trading dates, invalid OHLC and zero/nonfinite volume rather than fabricating data. The installed maintained calendar must have holiday coverage for every requested year; special exchange sessions may still require calendar updates.

The signal selector offers **BUY / SELL** and **CALL BUY / PUT BUY**, with **WAIT** when no setup qualifies. Both views use causal completed-session EMA20/50, RSI14 and ATR14 directional analysis. Entry/SL/TP are explicitly **underlying INR levels**, not option premiums. SELL means bearish research, not a delivery short order. CALL BUY/PUT BUY means underlying bullish/bearish bias only: no option contract, strike, expiry, liquidity or premium levels are available, so neither label is option-buy approval. Historical transition markers and signal history/CSV include completed-session availability times, source, dataset SHA256 and disabled execution status. Uploaded CSV is not a live feed, even if recently dated. Changing the display mode never enables short or options replay, PAPER, Telegram alerts or live orders.

The replay reuses EMA20/50, RSI14 and ATR14 signals on completed-session prefixes. Backtesting.py executes next-open market orders in **whole shares**, with no shorts, leverage, funding, live orders or Indian PAPER approval. INR capital, planned risk/allocation, symmetric all-in fees/slippage and fixed per-side fees are configurable estimates, not broker-specific statutory reconciliation. Overnight gaps can exceed planned budgets or stops. Ambiguous daily stop/target bars use the engine's conservative execution. A drawdown breach permanently halts further entries for that run, not already-open positions. This research protection is separate from existing crypto PAPER controls.

The stock's fully allocated whole-share buy-and-hold benchmark uses the same evaluation window and costs. Final liquidation and final equity are at the last session's **open**, not its future close. Session-return Sharpe/Sortino use 252 annual sessions, zero risk-free rate and at least 30 complete return observations; the final partial-session observation is excluded. Price returns exclude dividends. Rights/demergers, delistings and survivorship-biased symbol selection need separately verified data; this is not a total-return series or portfolio backtest.

Select a later evaluation start to retain prior indicator warm-up while evaluating only the holdout period. This is not rolling walk-forward optimization or independent strategy certification. Dataset/settings/start-date changes invalidate saved results. Equity CSV, trades CSV and strict JSON include canonical source data, SHA256, costs, evaluation start, execution assumptions and `execution_enabled=false`. Research files are downloadable, not automatically persisted to the production database.

No authenticated Indian data provider is enabled yet. Use data you have permission to store and analyze. Tapetide's discovered daily/weekly history tools are a possible future source, but require private credentials, verified response normalization and data-storage rights; its bridge is not the backtesting engine. Full BSE history coverage, licensed live feeds, multi-stock portfolios, optimizer/walk-forward orchestration and options execution remain separate follow-up work. Existing crypto scanner, workers and PAPER behavior are unchanged.

## Autonomous paper research

Settings includes saved Azure verdicts, summaries and concerns, separate timeout/network/schema errors, and completed-cycle worker diagnostics. A one-shot cycle is not proof of always-on supervision. Closed-trade metrics include average net win/loss and net expectancy; daily autonomous rejection counts and CSV distinguish blocked assessments from missed trades. Local and Cloud records remain separate until shared durable infrastructure is provisioned.

Settings now exposes **AI research mode**, an Azure connection test, and **Start/Pause paper automation**. Autonomous paper mode removes human approval for BTC/ETH USDT spot simulations while retaining evidence, position, freshness and loss-limit vetoes. Closed-trade net win rate, daily P&L/CSV, profit factor and realized drawdown are shown separately from scanner target accuracy.

### Setup notifications

The scheduled BTC/ETH USDT Spot worker queues confirmed hourly BUY/SELL research setups with reason, Entry/SL/TP, UTC candle close and expiry, PAPER decision/blockers, and separately labelled shadow blockers. A setup is not PAPER approval; Spot SELL is bearish research, not a short order. Invalid, incomplete, stale, or NO TRADE technical evidence does not queue a setup alert. All assessments remain in the research archive.

Setup identity is market, direction, and completed hourly candle, so changing blockers or repeated scans do not create duplicate setup messages. The existing persistent Telegram queue retains delivery retries and skips expired setups before delivery. This does not guarantee exactly-once network delivery if Telegram accepts a request but its response is lost. No Telegram configuration, delivery test, paid AI, or worker service is enabled by this change. Production requires a separate worker rollout for worker behavior, not just a dashboard deployment.

Crypto **Futures LONG/SHORT** and Deribit BTC/ETH **CALL BUY / PUT BUY** or **WATCH CALL/PUT** scans queue research alerts and attempt delivery using the existing Telegram configuration. Fresh chart signals use the same queue, including standalone charts; historical arrows, stale snapshots, invalid levels and NO TRADE do not alert. Messages identify BTC/ETH, product, exact contract, timeframe, closed candle, reason, strike and expiry. Qualified BUY plans include native BTC/ETH premium entry, modeled sell target, sell stop and conditional net return/rank. Underlying USD levels stay separately labelled; WATCH has no premium plan and is not buy approval. No Indian-market alerts or order execution are added.

Alerts deduplicate by product, pair/contract, timeframe, candle and action across scans and charts. Futures alerts expire at the next signal-candle boundary; Options expire at the earliest of that boundary, five minutes after the quote, or the selected minimum-days-to-expiry boundary. Telegram failures remain queued, with the existing five-minute retry interval, only while valid. Delivery can be retried by subsequent derivative scans/live chart refreshes or the shared-database worker; an expired option alert is not resent as fresh. Scan saves and queue inserts are atomic. Notification failures do not discard displayed market data. Settings > Telegram alerts shows configuration/delivery status. No new unattended Futures/Options scanning service is introduced: new alerts require dashboard scans or an open refreshing chart. The existing unattended research worker remains Spot-only.

### Optional Gemini Shadow Review

Existing Deterministic/Azure-assisted modes, optional Claude fallback, and historical/training shadow research remain available and unchanged. Gemini is an independent, default-off shadow reviewer, not a replacement AI mode or a trading approver.

Configure the worker environment or its owner-only `--secrets-file` privately:

```toml
MAXTRADE_GEMINI_SHADOW_ENABLED = "true"
GEMINI_MODEL = "YOUR-GEMINI-MODEL-ID"
GEMINI_API_KEY = "YOUR-PRIVATE-API-KEY"
```

Use an available `gemini-...` model that supports structured JSON output. For the dashboard, configure the same values in its environment or Streamlit secrets. Under Settings > AI research, enable **Gemini shadow review** and save its separate option. Both the private enable flag and saved toggle are required; disabling either stops new Gemini requests. Dashboard and worker must share `MAXTRADE_DATABASE`. Dashboard-only secrets are not automatically available to a separately hosted worker.

The existing worker makes at most one Gemini request per claimed symbol per 15-minute cycle, with a 30-second timeout and no immediate retries. Gemini receives the frozen primary-review evidence, after the paper decision/submission has completed. Its `CLEAR`/`VETO`/`UNCERTAIN` result, model, token usage, latency, evidence hash, and primary-verdict comparison are saved separately as `gemini_shadow`. Missing/invalid configuration, refusal, quota limits, or network failures produce a disabled/unavailable shadow result without changing paper approvals or existing AI modes. History > Records > Research archive displays both reviews. Verdict agreement is not proof of accuracy or profitability; this does not train a model or automatically promote strategies.

This uses the Gemini API, not Gemini CLI login quota. Enabling it sends the supplied research evidence to Google and may incur API charges depending on your account/model. Review Google's data-use terms and configure account-side quota/billing controls before enabling. No credentials, requests, worker service, or automation are activated by adding this code; always-on hosting and monitoring remain separate requirements.

Run `python -m maxtrade.worker --watch` on a managed backend sharing the dashboard's persistent `MAXTRADE_DATABASE` path for unattended 15-minute cycles. Streamlit Cloud alone does not provide this always-on worker or durable shared storage. Azure-assisted mode requires private credentials and incurs Azure charges; an AI review can veto but cannot override deterministic risk checks. Real orders remain disabled. See [deployment setup](DEPLOYMENT.md#autonomous-paper-operation).


For GitHub publishing, live-link hosting, and Hostinger shared-hosting limitations, see [DEPLOYMENT.md](DEPLOYMENT.md).

Research dashboard for CoinDCX spot/futures signals and Deribit BTC/ETH options premium scenarios and watchlists. Uses public market data only and never places orders.

## Prediction quality monitoring

Daily accuracy has separate **Spot**, **Futures** and **Options** selections, with category-specific summaries, details and CSVs. Daily Telegram reports also separate the categories. Forward scoring uses fresh 1h/4h evidence, next-timeframe-boundary entry and a 24-hour horizon; same-bar stop/target ties lose, expiry counts as a miss, and pending/gapped/invalid entries are unscored. Other chart timeframes can generate Futures alerts but are not added to this accuracy model.

Options accuracy is explicitly **underlying-direction target accuracy**, not option premium profit, a contract backtest or buy approval. Newly saved CALL BUY / PUT BUY and WATCH CALL/PUT candidates use their frozen Deribit perpetual stop/target in USD; CALL maps to LONG and PUT to SHORT. Multiple qualifying contracts share one sample per currency/timeframe/candle/direction, while retaining separate contract alerts. Legacy scans without this provenance are not retroactively scored. Options have no measured premium net-return or shadow-quality outcome metrics; modeled scenario returns are not realized results. Outcomes update on request or in an updated worker sharing the same database.

Spot/Futures accuracy separates target hits from net modeled outcomes. New resolved and expired signals include 10 bps fees and 5 bps adverse slippage per side; expiry uses the final completed close of the 24-hour horizon. Funding and borrowing are excluded. Legacy terminal records remain immutable and are excluded from net statistics when cost metadata is absent. Overlapping signals are not a portfolio return series.

New scanner snapshots archive `trend-breakout-volume-shadow-v1` evidence: 20-bar directional efficiency, ATR percentage, EMA regime, prior-range breakout, relative volume and completed higher-timeframe agreement (1h/4h or 4h/daily). CHOP below 0.25 efficiency, ATR above 5%, absent breakout, volume ratio below 1.2 and unavailable/conflicting confirmation block the **shadow candidate**, not the existing baseline or PAPER policy. Thresholds are frozen research hypotheses, not optimized or validated improvements. Reported volume is not order-book liquidity.

The Daily accuracy section displays purged 30-day forward folds comparing baseline and candidate signal outcomes, excluding overlap per market/timeframe. Confidence is a prior comparable net-win frequency with a Wilson 95% interval, requiring 30 non-overlapping samples of the same market, timeframe, direction, regime, candidate decision and version. Both the full horizon and recorded outcome evaluation must predate the decision. Insufficient evidence stays unavailable. Brier scores evaluate estimates frozen at fold start. This is forward shadow monitoring, not trained-model walk-forward certification, guaranteed accuracy or automatic policy promotion. New data must accumulate; older unversioned scans are not retroactively labeled.

## Run locally

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

Streamlit prints a local URL, usually `http://localhost:8501`. Main-panel controls and a full-width **Scan markets now** button avoid hidden sidebar actions. Per-market progress shows scan activity. **Signals**, **Chart**, **History**, and **Settings** tabs separate work areas, with bottom navigation on phones. The searchable List is the default; session-only watchlist stars, Cards and Table are available. Quotes remain scan snapshots, not streaming prices. History separates read-only **PAPER Positions** (Active, Closed and Cancelled) from **Records** (scans, accuracy and research). Account and automation controls remain in Settings. CSV exports and settings-change checks are retained. Scans run on demand, not automatically.

## CoinDCX credentials (configuration only)

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and edit the copy locally with your own `COINDCX_API_KEY` and `COINDCX_API_SECRET`. Alternatively set those variables in the server environment; environment values take precedence. Restart the app after changes. The API setup tab reports presence only, not successful authentication. No authenticated requests or orders are enabled.

Never send credentials in chat or commit the real secrets file. Use minimum exchange permissions and do not grant withdrawals. Real secrets, `.env` files, and scan data are Git-ignored. `.env` files are not automatically loaded. Public scans require no credentials.

## Mobile access

This is a responsive web dashboard, not a native mobile app or installable PWA. Localhost works only on the computer running it. Phone access requires separately configured trusted-network access or authenticated HTTPS hosting. Do not expose a credential-bearing server without access controls. The launch task remains loopback-only.

Spot and USDT-margined futures candidates are ranked by exchange-reported 24-hour volume before candle analysis. Raw volumes are not normalized across currencies/products and are only a discovery heuristic, not a liquidity guarantee. Each scan inspects at most 30 markets. Futures prices come from the public batch ticker, with candles requested only for selected active instruments.

Hourly candles are native. Four-hour spot candles are aggregated from four contiguous, completed hourly candles aligned to UTC; four-hour futures candles are native. Both feeds are sorted chronologically, deduplicated, and exclude unfinished bars. Stale or invalid candle data produces a DATA ERROR row rather than a signal; individual request failures do not discard other markets. Price shows spot last price or futures mark price, while entry uses the completed candle close.

## Candle chart
**Open chart in new tab** opens an authenticated chart-only workspace with collapsed settings and no research, option-chain or backtest panels. Use the chart's built-in expand control for fullscreen, and its camera control for a PNG. Remembered login restores access in new tabs; otherwise sign in again. **Save interactive chart** downloads a self-contained HTML snapshot (not a live connection). **Save layout**, **Load saved layout** and **Save layout to URL** preserve chart preferences; bookmarks contain no credentials. Browser drawings remain temporary and are not included in saved layouts.

Chart timeframes include 1m, 5m, 15m, 30m, 1h, 4h and 1d; bounded custom choices are 2m, 3m, 45m, 120m and 180m. Unsupported native resolutions are aggregated from contiguous source candles; gaps are never filled. Spot 5m history is limited to roughly 99 bars by the provider's 500-source-bar cap. **Custom UTC range** zooms within loaded history, not arbitrary historical retrieval. Intraday setups remain technical research only; autonomous paper assessment and contract watchlists retain the existing 1h/4h policy.

The Chart page includes a **Backtest** section for spot and futures snapshots. It replays the existing EMA/RSI strategy using Backtesting.py, fractional quantities, next-open market entries on new setups, one unleveraged position, fixed stop/target orders, and an allocation/risk cap. Configure capital in the market quote currency, fee/slippage basis points per fill, and an optional futures funding cost per eight hours. Download the simulated trade ledger and inspect net equity and drawdown.

**Strategy performance** compares replay equity with a fully allocated, unleveraged buy-and-hold long reference on the same venue, candles and cost assumptions. The 50-bar warm-up is excluded; the benchmark buys at the next open and liquidates at the final bar open. Benchmark exposure differs from the strategy's allocation/risk cap. Futures funding remains a synthetic estimate, not verified contract returns. Trade expectancy and profit factor use net simulated trade PnL, not scanner outcomes.

Sharpe and Sortino require at least 30 complete UTC midnight-to-midnight returns, use 365-day annualization and a zero risk-free/target return, and remain unavailable for undefined ratios. This minimum is not statistical certification. Monthly returns exclude partial calendar months. Valuations use bar-close UTC times except the final liquidation, which is recorded at its actual bar-open time without counting a later completed day. Nonpositive/non-finite equity makes the report unavailable. **Equity CSV** and **Performance JSON** include report data; JSON also includes candles, dataset SHA256, selection, settings and research-only assumptions for reproducible comparisons. Unsupported/non-finite candle metadata disables JSON rather than exporting invalid numbers. No third-party analytics dependency, PAPER equity/risk calculation, worker change, strategy promotion or real orders are introduced.

This is a small-sample historical replay, not live paper trading or strategy certification. Slippage is modelled as an additional cash commission; funding is an entry-notional elapsed-time estimate charged to both directions after replay, not historical funding or a cash constraint on sizing. Stop-first handling is used when a bar touches both stop and target. Remaining trades are liquidated at the final bar open. Gaps may exceed the risk budget; exchange lot sizes, liquidation, taxes and order-book fills are not modelled. Options returns are excluded because underlying candles are not option premium history.


Open **Chart** for CoinDCX spot/futures or Deribit BTC/ETH underlying candles. BTC loads automatically; Browse markets discovers other active CoinDCX markets. Live updates poll the candle API every 10 seconds while Chart is selected, including the forming candle when supplied by the feed. Disable Live updates to pause, or refresh manually. Automatic polling preserves chart pan/zoom; changing controls or leaving and reopening Chart may reset the view. This is REST polling, not TradingView or a tick-by-tick exchange WebSocket; a new fetch timestamp does not guarantee a new exchange price. Each open browser session makes its own requests.

The exchange-style chart has Candles/Line/Area modes, dark/light themes, optional EMA20/50, volume and RSI14 panels, linear/log price scale, a crosshair, pan, explicit price-scale controls, reset/autoscale, temporary line/freehand/rectangle drawings, image download and candle CSV. Ordinary wheel scrolling does not zoom the chart. Optional BUY/SELL arrows mark new completed-candle technical setup transitions, with availability time and reference levels on hover. Spot SELL is bearish research, not a short order. Options arrows are CALL/PUT underlying bias. Past signal records/CSV are recomputed from loaded candles, not contemporaneously archived recommendations; the initial warm-up setup is excluded. Separate diamond/cross markers show saved paper entry/exit events within the chart range on this database. The forming candle is display-only: confirmed indicators, setup arrows and backtests exclude it. Drawings are temporary browser annotations and are not persisted in the ledger. Available timeframes remain 1h/4h; this is not CoinDCX's native TradingView terminal or order-entry interface.

Options charts show the USD perpetual underlying, not coin-denominated option premiums. Candle arrows remain underlying direction only. A separate contract table/cards show qualifying premium BUY plans for the selected minimum/exact expiry; both CALL BUY and PUT BUY are long-premium positions. Automatic contract refreshes are limited to once per minute; manual Refresh or changed expiry settings forces a new scan. Failed refreshes hide premium plan cards; a matching underlying chart may remain with a saved-data warning. Invalid or gapped candles suppress new chart signals. Backtest results remain visible across price-only refreshes but are invalidated when completed OHLC history or replay settings change.

Price controls include visible vertical up/down pan, price-only zoom and reset without changing the time or indicator ranges. The chart toolbar also offers area zoom and zoom in/out; optional **Wheel zoom** is off by default to preserve normal page scrolling. Saved layouts retain wheel zoom and the selected time window, including custom UTC dates. **Back to desk** returns from the standalone chart in the same tab while retaining its selection. Entry/TP/SL lines distinguish OPEN PAPER positions, unfilled PENDING PAPER orders, and actionable research setups. When the latest candle has no actionable setup, the last loaded BUY/SELL transition may supply explicitly labelled **Previous setup** levels; these are historical, not a current entry or PAPER approval. Saved-paper and setup-display toggles control their respective overlays.

The OI panel separates provider quote/sample timestamps from fetch time. Options omit quotes older than five minutes, including quotes that expire while cached. Binance futures samples are rechecked against the existing two-period freshness limit on display. Partial option coverage is counted; stale, timeout, rate-limited and invalid/unavailable states leave **Refresh OI** available without affecting price candles. These are provider-labelled snapshots, not CoinDCX OI or streaming data.

## Historical research data

Download a bounded, resumable Coinbase Exchange research dataset without AI calls or trades:

```sh
.venv/bin/python -m maxtrade.historical --product BTC-USD --interval 1d --start 2016-10-06 --end 2026-10-06
.venv/bin/python -m maxtrade.historical --product ETH-USD --interval 1d --start 2016-10-06 --end 2026-10-06
```

Dates are UTC, start inclusive and end exclusive; only completed candles are accepted. The separate `data/historical.sqlite3` stores raw pages, SHA256 checksums, retrieval timestamps, validated candles and gap reports. Repeating the same range uses cached pages and verifies their checksums. A provider failure stops the run; rerun to resume, respecting rate limits. Conflicting stored prices are rejected, not overwritten. Missing buckets stay missing.

The ten-year daily download above was verified locally: 3,652 candles each for BTC-USD and ETH-USD, 100% bucket coverage. This does not establish price accuracy, profitability or complete crypto history. `--interval 1h` is supported, but long hourly/4h coverage is not yet verified. Coinbase USD prices and base-asset volume are not CoinDCX USDT execution evidence. Provider licensing/redistribution review remains required. Historical downloads are not contemporaneously archived evidence; no model training or paper-policy changes follow from ingestion.

### Causal shadow evaluation

```sh
.venv/bin/python -m maxtrade.historical_features --product BTC-USD --start 2016-10-06 --end 2026-10-06
.venv/bin/python -m maxtrade.historical_features --product ETH-USD --start 2016-10-06 --end 2026-10-06
```

The loader verifies raw-page checksums and requires contiguous complete coverage. Versioned daily features include EMA20/50/200, simple-average RSI14 (not the live Wilder RSI), ATR percentage, returns, volatility and relative volume. Features become available at candle close; five-day next-open-to-close outcome labels remain separate. Prefix-invariance and future-window mutation tests guard against future-price leakage.

The frozen research baseline takes sequential, full-notional five-day long trades when EMA20 > EMA50 > EMA200. The first 60% is development history; the next 20% contains four chronological evaluation windows and the final 20% is a held-out test. Outcomes crossing window ends are purged. No model fitting, parameter search or live paper policy modification occurs. Costs are 10 bps fees and 5 bps slippage per side. Always-long five-day trades and buy-and-hold are reported for comparison. This is not the current hourly stop/target strategy. Drawdown is realized closed-trade equity only, with no publication-delay, liquidity or intratrade-risk model.

Reports are persisted by SHA256 in `historical_evaluations`. Local runs of `daily-uptrend-five-day-v1` produced final-test BTC: 63 trades, 46.03% win rate, 40.10% net return, 25.70% realized drawdown; ETH: 36 trades, 44.44% win rate, 30.76% net return, 24.75% realized drawdown. Two of four earlier rolling windows lost money for each asset. These are hypothetical results, not evidence of improved live accuracy or permission to promote the policy. This holdout has now been observed; retuning needs a new untouched holdout and forward-paper validation. Statistical training and historical evidence integration into agent decisions remain pending.

### Hourly coverage and shadow context

```sh
.venv/bin/python -m maxtrade.historical --product BTC-USD --interval 1h --start 2025-10-06 --end 2026-10-06
.venv/bin/python -m maxtrade.historical --product ETH-USD --interval 1h --start 2025-10-06 --end 2026-10-06
```

UTC-aligned hourly ranges also report derived 4h coverage using only four contiguous completed hours. These local one-year downloads returned 8,750 of 8,760 hourly candles per asset: 10 missing hours, and 2,186 of 2,190 derived 4h buckets. Gaps remain missing; hourly-policy certification is not complete and ten-year hourly coverage is unverified.

Coordinated research now attaches `historical_shadow` from the separate research database. `MAXTRADE_HISTORICAL_DATABASE` can select another path; the default is workspace `data/historical.sqlite3`. This database does not upload automatically to hosted deployments. Complete daily data must have been retrieved/generated before the research time and end no more than two days before it. The raw-page loader verifies checksums. Current daily regime features and prior matured same-regime five-day samples are displayed and saved with the report; missing, stale or corrupt data is labelled UNAVAILABLE. No provider requests are made by this adapter. These retrospective samples are descriptive, not calibrated predictions or contemporaneous historical knowledge. They are deliberately excluded from Azure review and deterministic paper approval inputs; trade rules stay unchanged.

## Market research agent

Open **Chart > Market research > Run market research** for a coordinated evidence report. Completed 1h/4h technical evidence records venue, units, source and expiry. Alternative.me provides Bitcoin-focused fear/greed context; CoinDesk RSS supplies deduplicated, attributed headline links, not exhaustive macro/event coverage; Deribit BTC/ETH inverse perpetuals supply funding, USD open interest and spread context. Deribit liquidity is not CoinDCX execution liquidity. Missing, conflicting, stale or invalid evidence keeps the paper decision at NO TRADE. Options reports describe USD underlying direction, never option-premium risk levels.

Reports are saved separately from scans and downloadable as JSON. History includes archived reports and deduplicated internal worker alerts. These are historical observations, not refreshed recommendations. Provider timestamps and errors remain visible. Review provider terms before redistributing headlines commercially; articles are data, never tool instructions.

## Paper simulation

The chart's PAPER blockers retain their original saved text and now include the evidence required by the existing gate. Account context includes equity, daily P/L and the unchanged 3% daily loss limit. Unknown blockers remain conservative; clearing one condition is not approval. The display neither submits orders nor removes worker vetoes or changes automation/risk settings.

Above-chart 1h/4h checks show LONG agreement, freshness, missing timeframes and assessment age. Setup invalidation follows the existing completed-candle EMA/RSI rules and does not move an existing paper position's saved stop. Snapshot replay rejects missing, duplicate and unaligned candles instead of bridging or filling gaps; this is not certification of the combined hourly/news/Azure policy.

The chart's Trade decision panel separates completed-candle LONG/SHORT setups from paper eligibility. It shows research entry/stop/target only for fresh candidates, account gates and worker heartbeat above the candles. Stale candles or missing matching full research remain NO TRADE; technical direction alone never authorizes a fill. Settings shows the latest saved autonomous decisions and their blockers.

The supervised worker continues public-data research and existing-position reconciliation if private integration configuration is missing or invalid, but explicitly blocks all new entries. Azure-assisted mode still requires a successful CLEAR review; missing keys are not bypassed. A running process without a recent completed-cycle heartbeat is not evidence of healthy trading automation.

Settings includes a paper account with a default-on kill switch. Only BTC/ETH USDT spot BUY entries are supported. Fresh unanimous LONG evidence, manual news/event review, available account state and risk approval are required to queue an entry. The reviewed snapshot authorizes only the immediately next hourly open; it is not revalidated as a fresh recommendation at fill. Completed hourly bars reconstruct simulated fills, with 10 bps fees and 5 bps slippage per side, stop-first exits, 1% planned risk, 25% allocation cap, one pending/open position globally and a 3% realized daily-loss veto. Gaps can exceed planned risk. Equity excludes unrealized P&L; capital is fixed after the first decision. Kill switch cancels pending entries, not open positions.

Positions and their source snapshots persist in SQLite, with duplicate-entry prevention and CSV downloads. The worker queues eligible simulated entries only when autonomous paper policy is enabled; it never sends exchange orders. Completed cycles save a heartbeat and verified daily online backup. Unattended operation requires an awake Mac or a managed persistent backend. Cloud-local SQLite and same-disk backups can disappear on redeployment. Futures/options paper fills remain excluded. See [DEPLOYMENT.md](DEPLOYMENT.md).

Dashboard access requires server-configured username and hashed password. No default credentials exist. See [DEPLOYMENT.md](DEPLOYMENT.md) for private setup, session limitations and hosted access precautions.

## Saved scans

Each completed scan is saved locally in `data/scan_history.sqlite3`, including DATA ERROR rows. Open **History** to inspect and export previous snapshots after a restart. The viewer lists the latest 50; older records remain in the database. This directory is Git-ignored. Back up the file to preserve history. Storage failures do not hide current results. Archived signals are not paper fills or realized performance.

### Gold-backed tokens and daily accuracy

Signals > Asset group > Gold-backed tokens filters active CoinDCX PAXG/XAUT spot or futures listings. Availability depends on the current venue catalog. These are gold-backed crypto tokens, not MCX gold options; the Deribit options watchlist remains BTC/ETH only.

History > Daily accuracy records new LONG/SHORT scan predictions with their market pair and completed signal-candle timestamp. Repeated product/pair/timeframe/action signals from the same candle count once. Older snapshots lacking provenance and options/NO TRADE rows are not scored. Entries use the first timeframe boundary strictly after the scan was saved, avoiding retrospective fills. The next 24 hours are checked with completed hourly OHLC bars; a stop/target tie counts as a loss, stop gaps use the adverse opening price, and an entry already outside stop/target is invalid.

Target accuracy is wins divided by wins + losses + 24-hour expiries. Expiries count as misses; pending, data gaps and invalid entries remain separately visible and unscored. Daily grouping uses UTC scan date, not closing date. Per-prediction outcomes and daily CSV are available. Update outcomes fetches public candles only on request, with a recent 480-hour lookback; older missing history cannot be reconstructed with this update path. Final outcomes are immutable, but providers may revise historical bars before scoring. This is a gross-price scenario evaluation, not actual fills, fee-adjusted profitability, option-premium accuracy, or certification. Cloud-local records may disappear on restart; no background scheduling or durable storage is activated.

### Fresh Historical Gap Audit

Cached ingestion does not refresh missing buckets. Recheck a saved dataset with bounded fresh requests:

```sh
.venv/bin/python -m maxtrade.historical --product BTC-USD --interval 1h --start 2025-10-06 --end 2026-10-06 --audit-gaps
```

Repeat with `ETH-USD` for Ethereum. The audit verifies original raw checksums, requests gap windows with adjacent candles, and saves fresh raw responses, retrieval times, SHA256, recovered bars and overlapping provider revisions in `historical_gap_audits`. At most 20 requests are allowed, each covering at most 300 hourly/daily buckets. It never fills or overwrites the original dataset and cannot approve trades.

The 2026-10-07 fresh checks recovered zero of the 10 missing hours per asset; adjacent candles were unchanged. Both assets still have two five-hour gaps and incomplete derived 4h coverage. Full-range hourly-policy certification remains blocked. Independent source verification or an explicitly designed segment/reset policy is required; interpolation is not execution evidence.

## Verification

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Public API references: [CoinDCX documentation](https://docs.coindcx.com/). Spot uses `api.coindcx.com/market_data/candles`; futures uses `public.coindcx.com/market_data/candlesticks` (`pcode=f`) and `/market_data/v3/current_prices/futures/rt`. HTTPS certificate verification stays enabled.

## Signal method

The research signal uses 20/50 EMA ordering and Wilder-smoothed RSI(14) for trend and momentum alignment. Candidate risk levels use the simple mean of the last 14 true ranges (ATR): 1.5 ATR for the stop and 3 ATR for the target. Spot signals do not recommend shorting. These rules are a baseline for testing, not a validated or profitable strategy. Fees, slippage, funding, and portfolio sizing are not modeled.

### Prediction Benchmark

Daily SHADOW training reports include `out_of_sample_benchmark`: pooled walk-forward Brier loss, a training-only positive-rate baseline, Brier skill (positive is better), fixed probability reliability bins, and regime-specific losses. A lower loss is a comparison result, not proof of statistical significance or calibration. The scaler and classifier are fitted only on training samples whose outcomes mature before each test fold. Registry version `daily-logistic-shadow-v2` preserves previous model records.

The fixed `p >= 0.5` subset reports mean five-day net outcomes alongside all scored outcomes, with a one-day entry delay and 10bps fees plus 5bps slippage per side. These are sample outcomes, not portfolio returns or CoinDCX hourly execution results. Thresholds are not tuned on these test folds. Retrospective folds are not an untouched prospective holdout; repeated experimentation on them requires new forward evidence.

Frozen prospective forecasts are scored only after maturity and only as of the requested decision time. Daily five-day forecasts overlap, so their sample counts are not independent observations. Probabilities remain uncalibrated, automatic promotion stays disabled, and PAPER risk gates are unchanged.

## Crypto options research

Select **Options**, BTC or ETH, **Minimum days to expiry** (3 days, 1 week/7 days, 10 days or 15 days), then an actual UTC expiry date and scan. These are minimum horizons, not promises that a contract exists exactly that many days ahead. Only available dates within the selected minimum and 45 days are offered. No eligible expiry means no scan. The source is **Deribit**, not CoinDCX. Public `get_instruments`, `get_book_summary_by_currency`, `ticker`, and `get_tradingview_chart_data` endpoints require no keys. See [Deribit API documentation](https://docs.deribit.com/).

Signals and Chart use the same selected expiry for the scan and chain table, with an independent strike-range display filter. Changing currency or expiry settings hides mismatched scan results and invalidates the chart contract cache. The exchange-style table pairs CALL quotes on the left and PUT quotes on the right of the highlighted USD strike, with bid/ask/mark, IV, open interest, volume, quote status and validated premium levels for scanned BUY candidates. CSV exports only the selected expiry and strike range. Quotes refresh on rerun after 60 seconds or manually; expired plans are not labelled current in the chain. Premiums are BTC/ETH; strikes are USD. No CoinDCX public options-chain endpoint was found in the official reference inspected, so this fallback is explicitly labeled Deribit. Candle setup arrows describe underlying CALL/PUT bias, not option-premium entry or exit signals.

Worker cycles record aligned autonomous technical signals and automatically score unresolved outcomes. Private Telegram bot configuration, delivery testing and persisted retries support PAPER ONLY decision/position alerts. Daily UTC reports separate closed-trade net win rate from technical target accuracy, with a next-day provisional report and 48-hour update. Setup and limitations are in [DEPLOYMENT.md](DEPLOYMENT.md#telegram-paper-alerts); credentials and always-on hosting are separate prerequisites.

Open coin-quoted contracts in the selected eligible expiry are shortlisted by reported USD volume; the chosen scan limit inspects at most 30 (10 on Chart). The selected 1h/4h interval applies to the underlying Deribit perpetual trend, not option-premium candles. Four-hour bars are aggregated from completed hourly bars. Candidates require aligned underlying EMA/RSI direction, absolute delta 0.25–0.75, a two-sided spread at most 10%, open interest at least 10 base coins, positive 24-hour volume and nonzero bid/ask sizes. Quotes older than five minutes, invalid Greeks, missing/crossed quotes, and closed books produce DATA ERROR, not candidates.

`CALL BUY` / `PUT BUY` additionally requires a fresh underlying signal and a qualifying **24-hour premium scenario**. Entry is the quoted ask. The `blackscholes` library prices the option at the underlying technical stop/target after one day, with zero interest rate and IV reduced to 90% of current exchange IV. USD model prices are converted to native coin at each scenario's underlying price. Each exit level is anchored to the current bid using its scenario/current model-price ratio. Exit slippage is 2%; each side's modeled taker fee is `min(0.0003 coin, 12.5% of premium)`. Levels must satisfy `0 < stop < bid <= ask < target`, positive net profit and net reward/risk at least 1.5. Both CALL and PUT plans buy premium first and sell to close. Review exit at 24 hours if neither level has been reached; no exit order or reminder is scheduled.

Qualified plans rank by **conditional modeled net return among the scanned contracts**, not expected return, win probability, or a guaranteed best contract across the market. Missing index/model inputs or insufficient net reward/risk leaves a trend-aligned candidate at WATCH without premium levels. Lists, cards, chain, scan CSV and Telegram carry the same native-currency plan; archived snapshots are not live quotes. CSV preserves pricing inputs, model version, quote time and modeled loss/return. Exchange IV/Greeks and flat-IV/zero-rate scenario assumptions are not a validated volatility surface. There is no premium backtest, realized premium accuracy or portfolio sizing model. Stop fills and returns are not guaranteed; options can lose their full premium.

CoinDCX options execution, all other order placement, and authenticated account access remain disabled. Backtesting and paper-trading records should be added before considering any execution integration. Cloud-local history is shared across users and may disappear on restart or redeployment; it is not durable private storage.

See [ROADMAP.md](ROADMAP.md) for remaining phases and acceptance criteria.
