# Strategy validation and historical-study fidelity

The November 5 historical study tests an original Canadian equity technical hypothesis. It does not validate the current live advisor or establish an after-cost advantage over the S&P 500. Improving application reliability does not establish an investment edge.

## What is shared today

Live screening and the historical study share `indicators.features`, `PriceHistory`, `signal` and `risk_bucket`. These provide causal completed-bar features, breakout detection and conservative sector groupings.

The remaining policy is not one shared engine:

| Area | Historical study | Live advisor |
| --- | --- | --- |
| Regime | Original two-state SMA50 rule and supplied regime series | Multiple horizons, transitions and instrument-specific benchmarks |
| Sizing | Historical float implementation and fixed assumptions | Decimal account sizing, confirmations, orders, approved intents, FX and unprotected-position reserves |
| Exits | Alternative trailing 4ATR or fixed 2R execution assumptions | Review targets, current evidence, frozen legacy commitments and dated owner decisions |
| Allocation | Monthly core target at the next open | Account-specific allocation proposals subject to owner approval |
| Research | Technical price history | Issuer evidence, events, news, macro and AI interpretation |
| Execution | Daily-bar approximations and assumed friction | Actual manual orders and confirmed fills |
| Costs | Assumed trading friction | Recorded execution costs and separate API operating expenses |

No change in this foundation work silently replaces the historical simulation's regime or exit behavior. Its cached results remain the original experiment. A shared policy engine for the remaining decisions is outstanding work.

## Reproducibility and safe presentation

New simulation results retain `research_policy`, `policy_fingerprint` and `live_policy_supported: false`. The manifest includes the full assumptions, original policy description, shared component names and SHA-256 source digests of the simulation and indicator modules. The fingerprint covers the canonical manifest; a changed cost assumption, exit hypothesis or implementation produces a different identifier. Input symbols, sectors, dates, source URLs and CSV hashes belong to the enclosing report.

These identifiers identify a recorded experiment. They do not prove source correctness, represent cryptographic authentication or certify strategy performance.

`report_validation()` supplies the API and report display with policy gaps and required validation. Archived reports without a consistent manifest/fingerprint are `LEGACY_UNVERIFIED`. They are not retroactively assigned the current engine or strategy. Reports with consistent metadata remain `RESEARCH_ONLY`; a stored field claiming live support cannot override this boundary. Original files and numerical results are not rewritten when metadata is read.

## Requirements before claiming an investing edge

1. Freeze a precise shared entry, regime, allocation, sizing and management policy. Record the live version, its parameters and its experiment identifier before evaluating outcomes.
2. Predeclare hypotheses, cost assumptions, evaluation periods, risk limits and success criteria. Retain every alternative examined, including failures. Reserve untouched observations or forward periods; selecting the best of the existing exit scenarios is not an independent test.
3. Use point-in-time universes including delistings and documented corporate actions. Preserve evidence availability times and source versions. A current model's historical explanation is not historical news evidence.
4. Compare matched S&P 500 total-return wealth in the account currency with the same external cash flows. Include drawdown, cash drag, friction and API operating costs. Do not invent missing flow valuations, historical FX or account history.
5. Stress gaps, missing data, transaction costs and reasonable parameter changes. Report uncertainty and the economic size of any apparent advantage relative to costs.
6. Measure technical-only, regime-assisted and AI-assisted decisions prospectively. Save signal eligibility, AI vetoes or changes, owner decisions and actual fills separately. Repeated daily recommendations are not independent trades.

The current performance service and process scorecard support prospective measurement. A few successful trades, functional test results, a higher win rate or one favorable historical scenario do not satisfy these requirements. The application must continue to state that a durable, after-cost S&P 500 advantage is unproven.
