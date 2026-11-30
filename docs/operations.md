# Operations

## Daily use

Press Run cycle on Overview for all accounts or the selected account. The job continues while you work through the queue. Keep Docker/computer running. Refreshing a closed market still uses its last completed daily close; crypto closes use UTC days. Intraday quotes are delayed references and cannot create a completed breakout. If crypto venue candles are unavailable, a validated recent quote can value the holding; the historical-data gap remains explicit and cannot qualify a new technical entry. Small crypto unit prices/costs retain up to eight decimals in the UI. Review the result timestamp before acting.

Needs attention contains every outstanding account check, question, trade decision and execution follow-up across all accounts, even when the selected cycle scope is narrower. Rows start collapsed; choose the action you want to review. One form opens at a time. Approve action records a decision; Decline rejects it. Holds and watches are informational. Saving account facts, evidence or resolutions automatically revalidates dependent tickets without an AI call. Some gaps still require a fresh cycle or waiting for a valid setup.

Place trades manually at your broker and record actual fills. Fill quantities can be fractional to eight decimals. Fees and net settlement use the selected account's cash currency; execution price uses the instrument's quote currency. Foreign fills require the actual execution FX rate. Record only confirmed executions, not planned orders. Partial fills do not count as the whole intended trade.

For a completed purchase, enter the number of shares or coins and the **Price for one share/coin** from your receipt. The app calculates the total before you save. Leave **My broker charged an extra trading fee** off when there was no separate charge. If there was a commission, enter only that extra amount; the full purchase total never belongs there. Purchases show money taken from the account; sales show the money added after the charge. A charge as large as the investment itself requires an explicit receipt check. Optional confirmation numbers must identify the actual trade, rather than just naming the broker. Receipt totals can be supplied for the existing consistency check.

Management reviews also appear for informational HOLDs when an override, trigger, missing mandate or review date needs an owner decision. Open the row and choose dated retention terms, a possible-exit review, or a valid original plan. Record purpose, horizon, quote-currency stop/target semantics, rationale and the next review in your local time. Saving retention terms schedules the next review; a new trigger or position change can reopen it. Exit review remains open until a further decision. These decisions preserve the original entry plan and create no broker order, protection or fill.

## Accounts and history

Open the Portfolio tab to add separate accounts for separate broker/currency ledgers. Account type and strategy profile are distinct; crypto accounts automatically use fractional quantities and the crypto profile. RRSP is available now for later data entry. No account has assumed holdings, cash, contribution room or transfer buying power.

Update balances records a dated statement, including every held instrument. It preserves old facts and explicitly marks missing-trade history. If you know the missing transactions, record them instead. Do not supply both a snapshot and its included earlier fills as new activity. Quantities are positive; average cost is account-currency unit basis and can be unknown. Confirmed holdings, cash and working-order status can be valued from current reference prices without a separate broker equity total. If a broker total is supplied, the independent 2% discrepancy check still applies. Combined reported totals are retained as owner notes and never split into fabricated per-account balances.

For ordinary deposits, withdrawals, dividends, fees, splits and position transfers, use Record activity. A share transfer does not invent cash proceeds or realized profit. Record a matching cash/position movement in the destination account separately with actual facts.

More account tools contains account editing, CSV import, record corrections and manual working-order entry. Selecting a tool opens its form in the Overview queue. CSV is previewed before atomic application; invalid rows prevent importing. Use exact symbols (MSFT, VFV.TO, BTC-CAD), positive cash amounts and explicit CAD/USD cash currency. Naive timestamps use America/New_York. Source broker references deduplicate within the account.

History is read-only and exposes transactions, snapshots, orders, decisions/events, completed cycles and the historical source archive. Correct a record under More account tools opens the correction form on Overview; original rows stay intact. Approved plans can close their unexecuted remainder, but a linked working broker order must be updated first. Check normal orders after a new cycle; standing stop orders stay visible under Working orders in Portfolio. Confirm fills, cancellations and expirations at the broker before recording them. Still working records an audited check without changing balances or order status. Existing protection issues and overrides remain explicit queue items.

Purchases and sales in History show the quantity, price for one unit, extra charge and account total in readable fields. A corrected entry is explicitly excluded from current balances; its original saved data stays available in collapsed details. Replacement records appear first when their trade time matches the corrected original.

## Performance measurement

Expand an account in Portfolio to see its S&P 500 comparison and measurement health. CAD accounts use VFV and USD accounts use SPY. The displayed window identifies which actual valuations support the comparison; a current portfolio value by itself is not a return.

Historical valuations use completed exchange sessions for equities and UTC daily boundaries for crypto. When missing crypto history prevents a complete historical window, the worker also retains a separate forward series from actual fresh, delayed quotes on the recorded cash and holdings. Every holding, including small balances, needs a verified listing, a quote timestamp no more than 30 minutes old and any required dated FX. Missing prices stay unavailable; current quotes never fill old daily prices or create past broker statements.

The forward comparison needs two valid observations on different UTC dates. It uses the first complete, comparable observation for each date. A daily ETF close supplies the benchmark only while its market is closed; an observation during the ETF session cannot substitute yesterday's close for a simultaneous benchmark price. The configured after-market weekday run can collect comparable boundaries when its sources are available. The measurement panel shows the count, latest observation time and any remaining blocker.

Use **Refresh prices and valuation** for a quote and valuation refresh without an AI research call. Additional observations on the same UTC date do not establish another daily return boundary. A later correction or backdated transaction can exclude an observation that used different cash or quantities; its original evidence remains retained. An unknown-history statement starts a new supported measurement epoch.

Broker trading fees are already included in the account's recorded value. API costs are separate operating expenses and are not invented brokerage withdrawals. All-in benefit remains unavailable until historical billing-currency FX, shared-cost allocation and final request costs support it. Transfers need actual market-valued flow boundaries, and deposits or withdrawals without an observed boundary can prevent a time-weighted return. Consolidated returns need aligned account windows and historical reporting-currency FX. A short positive window or zero observed closing drawdown does not establish a durable strategy advantage.

Process metrics count effective fill records after excluding corrected originals, with saved and corrected record counts kept separately. Their reporting period uses record-creation times, rather than claiming that every recorded execution occurred in that period.

## Configuration

Settings fixes the model to gpt-6.1-sol. High reasoning is the default; xhigh and max are available. Both public research and the private portfolio analysis use the same configured effort. Configure one Monday–Friday cycle and automatic AI research independently: a scheduled refresh with automatic AI disabled only updates market data. The schedule includes weekday exchange holidays and uses the last completed session for closed exchanges. Docker/computer must be running. Public web research permits 12 tool calls by default, configurable from 3 to 20; unused calls are not a requirement to spend. Universe/core ETF and policy changes create a new strategy version and supersede old actionable proposals; request a fresh run after changing policy. Strategy review is advisory, never an automatic rewrite.

Keep OPENAI_API_KEY and generated local credentials in .env. Restart API and worker after environment edits. Budget controls use saved Settings after first initialization; `.env` edits do not overwrite them. API operating costs are USD and remain separate from broker P/L. The ceiling is US$100/month and US$4/job. Weekday pacing can be advisory or enforced, and paid research pauses on weekends. The testing month uses advisory pacing and may exhaust its allowance early. With enforced pacing the daily amount resets at midnight America/New_York, including DST, without rollover. Settings shows spending, unresolved reservations and actual available capacity. Both model stages and tool fees share the ceilings; full-cycle preflight checks capacity before public research. Provider token counting improves reservations, with a conservative fallback. Full provider output stays archived when private context is bounded. Unknown outcomes keep their reservation and paid requests never automatically replay. Estimates are not an external provider billing cap.

## Backup and recovery

Foundation testing uses US$100/month, US$4/job and advisory weekday pacing. The monthly and job limits remain enforced even when daily pacing is advisory. Settings identifies the saved policy as authoritative and shows drift from container startup defaults. Changing a budget, model effort or schedule preserves investment approvals; changing investment policy supersedes only undecided proposals. Approved intents remain visible until filled or explicitly closed. New advice expires at the next relevant trading-session close, rather than overnight before the broker opens.

Use Settings > Source health to distinguish retrieval failures from successful empty results and stale cached evidence. Yahoo news search, issuer feeds and disclosures have independent freshness and circuit-breaker state. Primary-source coverage is uneven; an absent feed is not proof of no adverse news. SEC discovery requires a real configured contact user agent. Current confirmation can omit a broker equity total while verifying cash, positions and orders; a supplied broker total must actually be current. Never resubmit an old total as a new fact.

Portfolio shows each account's valid S&P 500 measurement window, matched benchmark value, observed drawdown and cost limitations. Missing flow-boundary valuations withhold time-weighted returns; incomplete historical billing FX and shared-cost allocation withhold all-in alpha. History labels older technical studies as research simulations; they do not validate the full live decision process.

Run `scripts/backup.ps1`. Binary pg_dump output is written inside PostgreSQL and copied without PowerShell transcoding. Keep an off-device secure copy of dumps, .env and local-backups. The before-refactor dump is under local-backups/database; original Markdown and prior runtime copies are under local-backups.

Normal restart: `docker compose restart`. Upgrade: back up, then `docker compose up -d --build`. Never remove the live database volume. `scripts/restore.ps1` restores a named dump to a separate database for inspection; verify counts and financial state before deliberately switching the connection. Restore never overwrites the live database automatically.

Health: `docker compose ps`; logs: `docker compose logs --tail 100 api worker web`. Failed jobs preserve their error and never auto-replay potentially billed work. After an interrupted worker, review API usage and choose a new manual run only when appropriate.

## Development

Run `scripts/test.ps1`. All Python, TypeScript and browser checks run in Docker. Test fixtures require both ALLOW_TEST_FIXTURES=true and the dedicated stock_advisor_test database name. Production startup never seeds test quotes, actions or holdings. The test stack has no OpenAI key. No host Python or Node installation is needed.

## Historical research

Run `scripts/backtest.ps1` for a five-year Canadian equity technical-rule study. It uses real public data and a hypothetical C$10,000 account, with no AI key and no financial-record writes. Open History > Cycles for saved backtest links. Historical runs there retain the full per-symbol evidence after trade tickets expire.

Use `scripts/backtest.ps1 -ReportName 2026-11-05 -CacheOnly` to reproduce the saved dataset without redownloading prices. `-Period 2y` or `10y` changes the download window; a 253-session warmup is required. Data and report artifacts stay under ignored local-data/backtests. The API mounts that folder read-only; no files outside it are served. Report links use the existing localhost web port.

The study reports trailing-4ATR and fixed-2R exit assumptions, 0.3%/0.6% one-way cost sensitivity, 100% VFV total-return and 80% VFV/20% cash references, drawdowns and trade records. It does not recreate historical AI/company-news judgments, the owner's account history or a crypto strategy. Present-day universe selection introduces survivorship bias. Use the result to identify questions for better testing, not to silently rewrite live policy.
