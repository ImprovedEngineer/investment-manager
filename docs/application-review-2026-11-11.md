# Application and strategy review — November 11, 2026

The application has useful accounting and execution safeguards, but it has not demonstrated an investment advantage over the S&P 500 after all costs. Improving prompts and collecting more headlines is currently optimizing an unvalidated decision process. Yesterday's changes improved operational controls; they did not establish that the trading strategy works.

This review inspected the source, the live application's saved settings and historical outputs, provider-health audit records, the cached technical study and its trade/equity data. It also reproduced calculations offline and checked primary documentation. Today's running job was left untouched. No policy, budget, account, order, transaction or service was changed, and no new paid model request was initiated by this audit. The running job can update its own data independently of these observations.

During the audit, today's user-started job completed its two paid stages but failed publication for an unsupported citation. Its known estimated costs were US$0.55004950 for public research and US$0.39250100 for private analysis, totaling US$0.94255050. No new portfolio report was published. It was not retried by this audit.

**The testable objective should be explicit.** A useful proposed objective is whole-portfolio wealth versus an investable S&P 500 total-return alternative in CAD, with identical starting capital and external cash flows. Report trading/FX costs, operating costs, drawdown and active-sleeve attribution separately. This is a proposed evaluation standard, not an instruction to change existing holdings. A lower drawdown is valuable, but it is a different success criterion from a higher net return.

## What the available evidence says

The saved study traded from November 8, 2022 through November 4, 2026: approximately four years after warmup. It used a hypothetical C$10,000 portfolio and 49 presently selected Canadian stocks. At 0.3% costs per side:

| Simulated policy | Total return | Annualized return | Maximum drawdown |
| --- | ---: | ---: | ---: |
| 100% VFV total-return reference | 116.70% | 21.39% | -19.05% |
| 80/20 core/active, trailing 4ATR exits | 95.32% | 18.27% | -17.69% |
| 80/20 core/active, fixed 2R exits | 122.40% | 22.19% | -19.54% |
| 80% VFV / 20% cash | 85.99% | 16.83% | -15.41% |

The trailing variant lost approximately 3.12 percentage points of annualized return to VFV. Fixed 2R exceeded VFV by approximately 0.79 points annually, ending only C$570.60 ahead. Its 5.71 percentage-point difference in cumulative returns means 2.63% greater terminal wealth, not a 5.71% relative wealth advantage.

This is not evidence to adopt fixed targets now. That variant was selected from the observed results, has no independent holdout, uses current surviving securities and current sector classifications, and does not reconstruct historical company news, manual checks, overrides, US stocks or crypto. Much of the 2022 bear market falls into warmup, and the study does not cover 2000, 2008 or 2020. Fixed 2R lagged VFV in the first half (+61.05% versus +64.21%) and led in the second (+38.10% versus +31.96%). Its five largest active gains supplied 57.8% of net active trade P/L. These observations warrant robustness testing; removing individual trades would change subsequent sizing and is not a valid literal counterfactual.

The live policy is also different from both simulations: the backtest mechanically trails stops daily or sells at fixed targets, rebalances the core monthly including sales, and uses an older SMA50 market filter. Live management uses discretionary reviews, original plans and overrides, manually recorded protection, core-shortfall purchases and the newer multi-horizon regime. There is no shared deterministic implementation proving that the live policy behaves like the tested one.

Sources: `local-data/backtests/2026-11-05/results.json`; `apps/api/app/services/backtest.py:212`, `:236`, `:263`; `apps/api/app/services/portfolio.py:504`; `apps/api/app/services/risk.py:639`.

## Costs are part of the investment problem

Yesterday's successful public and private stages cost an estimated US$0.972637, excluding the rejected first private response. At an explicitly illustrative USD/CAD rate of 1.40 and C$12,000 portfolio:

| Operating-cost scenario | Annual cost in CAD | Share of illustrative portfolio |
| --- | ---: | ---: |
| That cycle cost on 260 weekdays | C$354.04 | 2.95% |
| Spending the entire US$100 monthly ceiling | C$1,680 | 14.00% |

These extrapolate one observed cycle and assumptions; they are not forecasts of actual future billing. A budget ceiling is not a spending target. Model, source, token and retry costs vary.

The fixed-2R study's C$570.60 terminal advantage spans 1,042 weekdays. Even ignoring compounding, it could fund at most approximately C$0.55 of operating expense per weekday. A fixed-return expense overlay eliminates that advantage at roughly C$94.77 per year. The overlay holds the original return path fixed and is not a rerun of order sizing under reduced cash.

With an 80% S&P core and 20% active sleeve, a one-period approximation is:

`portfolio excess return = 0.20 × active-sleeve excess return − whole-portfolio operating-cost rate`.

A 3% portfolio-wide cost drag therefore requires approximately 15 percentage points of active-sleeve outperformance merely to tie the benchmark. This is a hurdle calculation, not a forecast. A global core or crypto allocation changes the exposure equation further. Track broker-account performance and all-in economic benefit separately so expenses paid outside the brokerage account are neither hidden nor double-counted.

Reproducible calculations, the original report hash and transparent limitations are in `local-data/audit-2026-11-11/strategy-evidence.py` and `strategy-evidence.json`. An exploratory excess-return calculation also spans zero; it is not a selection-adjusted statistical validation.

## Findings that should drive the next work

**1. The ordinary news-ingestion layer is failing. High priority.** The live database contains no NEWS_LEAD, ISSUER_RELEASE or SEC_FILINGS observations. All 67 most recent `market.refreshed` audit records report a news-fetch DomainError and missing configured primary issuer evidence. All 67 securities have neither an issuer feed nor a CIK configured. The last published dossiers contain 22 fundamentals records, 22 price-history records and one history-gap record, rather than company-news evidence. Paid search is therefore rebuilding much of the evidence instead of enriching an existing research store.

The root cause of the external news failure was not established in this audit. Do not call it an API-format bug or rate limit without further evidence. The error is logged, but ordinary refresh gaps are not surfaced as a first-class feed-health state. Three failed attempts incur 0.4 + 2 + 4 seconds of programmed waits; across 67 symbols, that alone can add 428.8 seconds, before network time. Add provider-health reporting, sanitized diagnostics, a circuit breaker and reliable issuer/project sources before increasing search volume. Do not simply parallelize an unhealthy endpoint without respecting provider limits.

References: `apps/api/app/providers.py:73`, `:87`; `apps/api/app/services/market.py:419`, `:441`, `:469`; `apps/api/app/workers/runner.py:124`.

**2. An honest research gap can veto every purchase indefinitely. High priority.** Any coverage gap makes a category PARTIAL. Every BUY/ADD then requires complete instrument coverage and complete rates/macro, politics/geopolitics and sector-rotation coverage. This applies to passive core ETF allocation too. Yesterday all 23 instrument rows and all three market categories were PARTIAL. Exhaustive political or market coverage is not a realistic bounded admission requirement.

Replace global completeness with action-specific materiality. Unknown issuer identity, a material unresolved adverse disclosure, a near binary event, missing current price/spread, inadequate liquidity or unreliable account facts can remain hard gates. A non-exhaustive geopolitical survey should not itself veto every diversified ETF purchase. Keep uncertainty visible and price it into risk where appropriate; do not remove protections merely to manufacture buys.

References: `research.py:170`, `:594`; `risk.py:758`; `recommendations.py:75`.

**3. The application does not measure the stated benchmark objective. High priority.** Live account benchmarks are chosen as CAD → XIU, USD → SPY and crypto → Bitcoin. Current returns are unavailable across incomplete cash-flow/statement boundaries; that is prudent but leaves the app unable to establish live outperformance. There is no cash-flow-matched S&P comparison, active-sleeve attribution, operating-cost attribution or decision-outcome evaluation. A rising account-value chart does not establish an edge.

Separately, a CAD listing is assigned Canadian market context even when its economic exposure is US or global. VFV is assigned XIU despite tracking US large-cap equities. Separate settlement currency, underlying exposure, risk benchmark, policy benchmark and performance target. Start a clean prospective measurement period when necessary, preserving unknown past returns rather than inventing them.

References: `runner.py:62`; `market.py:511`; `portfolio.py:885`; `apps/web/features/accounts.tsx:143`. [Vanguard's VFV description](https://www.vanguard.ca/en/product/etf/equity/9563/vanguard-s-p-500-index-etf) confirms its US equity exposure.

**4. Scheduled equity tickets expire before they can normally be traded. High priority.** Recommendations have a fixed 12-hour lifetime. A 16:45 Eastern report expires around 04:45 the following morning, before the next 09:30 stock-market open. Friday reports expire on Saturday. Approved recommendations also expire. A later factual fill cannot be linked through the normal recommendation path unless the recommendation is still APPROVED; an order-only record can lose strategy attribution and fail to create the frozen position plan.

Use exchange-session-aware validity and fresh pre-execution checks. Preserve a historical approved intent for factual fill attribution independently of whether its research is still actionable. Keep quantity, account, side and duplicate-fill checks. The audit reproduced the actual fill-rejection predicate and the expiry arithmetic offline; it did not place or record a trade.

References: `research.py:804`; `recommendations.py:15`; `portfolio.py:387`, `:504`; `apps/web/features/work-items.tsx:60`.

**5. HOLD can bypass binding management commitments. High priority.** HOLD/WATCH/NO_TRADE returns eligible before stop/target checks. The backend recognizes a legacy CAPTURE/T1 fixed exit only if the model already chooses SELL/TRIM. A HOLD explanation can consequently reinterpret a fixed target as a review without a typed management decision. There is no deterministic live ATR trailing manager corresponding to the trailing backtest either.

Derive current management state independently of the model's chosen action: original stop and trigger basis, current approved protection, fixed exit versus review, override and its position lifecycle, and the dated human decision governing it. Detect contradictions for HOLD as well as SELL. Do not resolve ambiguous historical management by silently selling, loosening a stop or rewriting the original plan.

References: `risk.py:318`, `:277`; `portfolio.py:504`; `common.py:120`.

**6. The model receives misleadingly incomplete accounting semantics. High priority.** BUY/SELL requires `amount=0`; the ledger correctly derives the cash movement from quantity, converted unit price, fees and/or settlement amount. The AI-facing recent-activity list exports `amount` but omits fees, execution currency, original execution price, FX, settlement amount and computed cash delta. Prior reports repeatedly described normal zero BUY amounts as a missing-settlement gap. The model also sees an empty order list without an explicit verified-empty state and verification timestamp.

Send normalized transaction facts: original and account currencies/prices, quantity, gross amount, fees, signed cash movement, settlement provenance and correction linkage. Explicitly separate current confirmed balances, confirmed absence of working orders, unknown protection and incomplete historical cash flows. Valid bookkeeping should not generate recurring user chores.

References: `schemas.py:91`; `portfolio.py:48`, `:456`, `:757`; `research.py:510`, `:527`.

**7. Human intent is not durable enough across runs. High priority.** Previous-action context selects the latest recommendation per position and only that recommendation's decision. Once a new AI row supersedes a human-rejected recommendation, the older human reason can disappear from the next context. Older frozen notes can also retain UNKNOWN/USER OVERRIDE text after newer facts exist. Repeated model narratives can therefore replace current human intent or perpetuate stale uncertainty.

Keep last human decisions and current management policy separately from the latest AI commentary. Link proposals to stable position/decision IDs and require a material evidence change or an explicit owner decision before rearming rejected ideas. Preserve historical notes as history, not current authoritative state.

References: `research.py:463`, `:473`, `:763`; `common.py:120`.

**8. Some buy blockers are economic or operational, not research shortages. High priority.** At the audit snapshot, no latest screen was QUALIFIED_SETUP: 41 were WATCHLIST and 13 REJECTED. The entry policy deliberately demands a completed 100-session breakout, a long trend, a relative-strength rank, liquidity and history. Pullbacks are never executable setups in this version. Small settled cash, existing active-sleeve exposure, unprotected-position reserves and account reconciliation can independently leave no capacity for a buy.

The quick account-confirmation form resubmits the last reported equity with a fresh timestamp. Holdings staying unchanged does not make the old equity total current. The live marked/reported equity discrepancy was approximately 5.95%, beyond the 2% gate. The repeated old total makes the confirmation path a plausible contributor; the audit does not establish what the broker actually showed. Later statement imports also mark history as gapped whenever a prior source exists, even when current facts might reconcile.

Compute and display a pre-research feasibility report: setup, cash, sleeve, aggregate risk, account facts and remaining material research checks. Continue holding-risk monitoring, but do not spend candidate-research effort as though an unaffordable or unqualified candidate were ready to trade. Separate current-state confirmation from an unknown-history reset.

References: `market.py:567`; `risk.py:419`, `:459`, `:529`, `:579`, `:658`; `apps/web/features/work-items.tsx:204`; `portfolio.py:286`.

**9. Citation matching is provenance, not factual verification. High priority.** The check accepts matching URLs returned by search, including results that may not have been opened. It does not independently establish issuer identity, publication/event dates, financial period, currency, extracted support or contradictions. The audit's `verified` label overstates this check. HIGH confidence and COMPLETE coverage are model assertions, not calibrated investment probabilities.

Keep URL provenance, but add typed facts with entity IDs, event/publication times, source passages and materiality. Preserve conflicting evidence explicitly. Ask AI to interpret and challenge these facts and to retrieve missing material facts, rather than producing an expansive narrative that is subsequently treated as verified data.

References: `citations.py:30`, `:66`; `schemas.py:247`; `research.py:715`.

**10. Spending configuration and reservation math are confusing. High priority for operations.** The host `.env` is US$100/month and US$4/job. The running containers still contain their older US$90/US$2 environment defaults. Effective database Settings are US$100/US$5. Existing installations read saved Settings; restarting with a changed `.env` does not overwrite them. No values were synchronized during today's active job.

Yesterday's 16:45 job failed preflight with roughly US$2.94 remaining, although total daily estimated spend was only US$1.82 of US$4.76. UTF-8 bytes are priced as a conservative token bound, plus a 180,000-token search allowance; large estimates also trigger higher long-context pricing. The actual private request used 76,940 input tokens, while the stored context occupied approximately 271,891 bytes. Use token-aware estimates, measured stage bounds and transparent reservations while retaining the excellent rule that unknown outcomes remain reserved.

Operating settings and investment-policy versions are also coupled: saving Settings creates a strategy version and supersedes actionable recommendations, including approved ones, even for a budget-only change. Separate operating-cost configuration from investment-policy changes and preserve approved-order/fill attribution. This is another reason not to change today's settings casually as part of a read-only review.

References: `common.py:74`, `:137`, `:174`; `research.py:239`; `budgets.py:17`. [Official OpenAI pricing](https://developers.openai.com/api/docs/pricing) bills tokens and tool usage; bytes are an application-side estimate.

**11. Research depth is spread across the wrong work. Medium/high priority.** The public stage receives all holdings, watchlist names and core ETFs, without an explicit candidate-qualification or materiality priority. Stable fund information, benchmarks and previous AI prose are repeatedly sent. In the last completed context, instrument dossiers occupied about 154 KB, previous actions 46 KB and public research 45 KB. Previous AI narrative is therefore a substantial part of each new request.

Use daily deterministic monitoring and incremental event ingestion. Deep-research valid candidates and changed holding risks, cache stable issuer/fund facts, and refresh wider macro work on a deliberate schedule or material event. Preserve daily operation without requiring two full AI calls to reread everything every day. Evaluate AI's added value against a technical-only control, including the opportunities it vetoes or delays.

References: `research.py:115`, `:433`, `:463`; `runner.py:104`.

**12. Output reliability and evidence freshness still need engineering. Medium/high priority.** Account and ticker fields are free strings; the newer allowed-action contract is only a prompt constraint. One bad optional action can invalidate the whole report, as yesterday's paid attempt demonstrated. Price refresh is sequential across the universe, and 15-minute caches/30-minute quote freshness can be consumed by the full research cycle. A crypto history failure also returns before independent news/fundamentals collection.

Use schema-constrained identifiers, strict deterministic validation and differentiated handling of mandatory holding failures versus optional research ideas. Keep source retry/caching independent by data type, incrementally append bars, and obtain lightweight fresh quotes where necessary before execution. Explicit recovery already correctly reuses known paid public evidence without replaying searches; keep that safeguard.

Today's rejection demonstrates the source-contract problem concretely. One optional XEQT WATCH claim cited BlackRock's actual ETF factsheet URL, which was present in the public tool's returned source list but absent from the private-stage allowed citation list. The entire report was rejected, including its eight holding reviews. This is not proof that the URL was invented; it shows the difference between the retrieved source registry and the curated claim/allowed-source handoff. Stable source IDs and explicit source eligibility would avoid free-form URL reconstruction while keeping unsupported execution claims blocked.

The rejected claim said the factsheet content was dated April. A fresh audit retrieval of the [same BlackRock PDF](https://www.blackrock.com/gls-download/literature/fact-sheet/xeqt-ishares-core-equity-etf-portfolio-fund-fact-sheet-en-ca.pdf) showed October 2026, with data as of October 31. A mutable URL and the stored model/tool trace do not establish which PDF version the earlier request actually read. Cache/version differences and a model reading error cannot be distinguished from the retained evidence. Store document content hashes, retrieval timestamps, effective dates and supporting passages; matching a URL is insufficient for point-in-time fact verification. The audit did not accept or publish the rejected claim.

References: `schemas.py:256`; `research.py:579`, `:621`; `market.py:194`, `:230`, `:279`; `runner.py:124`.

## What should be retained

Decimal cash/share accounting, account and currency separation, immutable corrections, dated statements, approval/order/fill separation, no automatic brokerage execution, completed-session signals, conservative sizing and mandatory held-position coverage are worthwhile foundations. Source/result archives, known-versus-unknown API usage and explicit recovery are also useful. Withholding uncertain past returns is preferable to inventing performance. The cached study models friction, next-session fills, adverse stop/target ordering and gap losses and retains reproducible inputs.

These controls reduce accounting and execution errors. Passing functional tests does not validate an investing edge. The repair work should preserve them while making current facts and decision rules clearer.

## Recommended sequence and acceptance criteria

1. **Make success measurable.** Define the benchmark, cash-flow convention, currency, risk limits, horizon and all-in cost treatment. Create a verified prospective starting point, a matched S&P counterfactual, active-sleeve attribution, drawdown and operating-cost reporting. Do not backfill unknown history. Acceptance: every displayed return has a valid denominator, time boundary, cash-flow treatment and comparator.
2. **Repair the operational and data contracts.** Fix session-aware ticket validity/factual-fill attribution, current equity confirmations, normalized transaction/order facts, persistent human decisions, management-state contradictions and feed health. Acceptance: the next-session workflow works in a disposable test account; valid bookkeeping produces no false missing-settlement warning; stale totals are not freshly stamped; stopped/failed feeds are visible.
3. **Test one precisely defined strategy.** Share the same entry, sizing, regime, allocation and exit engine between live and simulation. Keep hypotheses simple and predeclare alternatives. Test longer point-in-time universes with delistings and independent holdouts, real frictions, cash drag and operating costs. Acceptance: an advantage survives untouched periods and reasonable cost/parameter sensitivities; a nicer in-sample chart is insufficient.
4. **Rebuild research around decisions.** Configure primary sources and typed facts, run feasibility checks before expensive candidate work, replace unbounded completeness with material checks and cache unchanged evidence. Acceptance: queries close named decision gaps, and coverage status describes what was checked rather than claiming exhaustiveness.
5. **Measure whether AI adds value prospectively.** Maintain clearly hypothetical parallel books for the same opportunity set: technical-only, technical-plus-regime and AI/news-assisted. Record signal, risk eligibility, AI veto/change, owner decision and actual fill as distinct events. Compare after-cost returns, drawdown, missed opportunities and turnover. Today's LLM can contain knowledge of later historical outcomes; retrospective AI explanations are not clean point-in-time evidence.
6. **Spend more only if incremental value justifies it.** Preserve the daily monitoring preference, but consider changed-evidence or weekly deep-research work instead of repeated full-universe synthesis. An API ceiling should constrain spending, not encourage using it. A passive benchmark remains the control the active features must justify exceeding.

There is no evidence-based reason to promise that this application will beat the S&P 500. There is a credible engineering and evaluation path to finding out. If after-cost active decisions do not improve results, keeping the accounting/risk workspace while avoiding unnecessary active complexity would satisfy the economic objective better than generating more trades.

## External evidence and audit reproduction

- [Vanguard VFV fund description](https://www.vanguard.ca/en/product/etf/equity/9563/vanguard-s-p-500-index-etf): practical CAD-listed US equity benchmark; dividends/distributions and currency conventions must be treated consistently.
- [S&P SPIVA Canada Mid-Year 2026](https://www.spglobal.com/spdji/en/spiva/article/spiva-canada/): 94.3% of Canadian-domiciled US equity funds underperformed their S&P comparator over ten years. This illustrates the difficulty; it is not a probability estimate for this application.
- [Bailey et al., The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf): selecting attractive results from tested alternatives can overstate out-of-sample performance.
- [Official OpenAI web-search documentation](https://developers.openai.com/api/docs/guides/tools-web-search) and [pricing](https://developers.openai.com/api/docs/pricing): deeper retrieval has token/tool costs and latency; tool usage alone does not establish evidence quality or investment value.
- [BlackRock XEQT factsheet](https://www.blackrock.com/gls-download/literature/fact-sheet/xeqt-ishares-core-equity-etf-portfolio-fund-fact-sheet-en-ca.pdf): live source used to check today's rejected citation and the limits of URL-only document provenance. This was an audit check, not an investment recommendation.

Reproduce the cached numerical review from the repository root with `python local-data/audit-2026-11-11/strategy-evidence.py`. It uses the standard library, reads the original report without modifying it, stores its SHA-256, and writes only the ignored audit output. Numerical sensitivity overlays are labeled and do not substitute for an exact-policy backtest or prospective validation.
