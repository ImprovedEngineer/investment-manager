# Foundation changes — November 12, 2026

The application review found real data, decision and measurement defects. Increasing the API allowance alone would have spent more on a process whose investing edge remains unproven. The original findings and cached-study comparison are in [the application review](application-review-2026-11-11.md).

## Applied changes

| Area | Result |
| --- | --- |
| Goal and measurement | CAD accounts compare with VFV and USD accounts with SPY, including crypto accounts. Bitcoin remains a crypto risk comparator. Report valid account windows, matched external cash flows, observed drawdown, benchmark wealth and opportunity gap. Withhold returns when required valuation boundaries are missing. |
| Costs | Broker trading fees remain inside broker NAV. Show API charges separately, including billed failures. Do not invent historical billing FX or allocate shared costs silently; all-in alpha remains unavailable without them. |
| Buy research | Prioritize every holding and affordable qualified/core entry. Export deterministic capacity and admission blockers before paid research. Require sourced material checks; uncertain macro coverage alone does not veto a core allocation. |
| Market context | Use several trend horizons, completed sessions, slopes and recent regime changes. A transition changes risk context; it does not imply an automatic liquidation or a fixed rotation timetable. |
| Exits and intent | Distinguish new profit reviews from binding legacy fixed exits. Compute management state independently of HOLD/SELL, including stop basis, current triggers, overrides and durable human decisions. Preserve approved intents and actual-fill attribution. |
| Evidence contracts | Fixed decision slots bind account/ticker pairs; stable source IDs restore exact URLs. Typed public facts retain dates, issuer identity, reporting period/currency and supporting passages when available. URL matching establishes provenance, not factual truth. |
| Source reliability | Replace the failing Yahoo news POST route, cache feeds independently, expose failed/empty/stale/unconfigured states, and stop repeated outages with circuit breakers. Discover only identifiable primary feeds and SEC mappings; never invent issuer IDs or a contact address. |
| Account facts | New confirmations can omit a broker equity total. Old totals are not freshly stamped. Unchanged statements preserve continuity and exact known total basis; changed snapshots still identify missing history. |
| Validity and budgets | Advice lasts through the next relevant trading-session close. Approved manual intents survive advice expiry and operating-setting changes. Saved Settings enforce US$100/month and US$4/job; daily weekday pacing is advisory during testing. |
| Historical studies | Identify new technical experiments with assumptions, source digests and fingerprints. Label the existing study as legacy research; it does not test the full live strategy. |

## Operating configuration

Weekday research is enabled at 16:45 America/New_York. Both stages use gpt-6.1-sol with high reasoning, with up to 20 public web calls during testing. The monthly/job ceilings and unknown-outcome reservations remain enforced. Saved Settings are authoritative after initialization; environment values are startup defaults. Trading, order placement and execution remain manual.

The live database was backed up before migration 0004. Ledger, fill, statement, position-plan and broker-order row fingerprints were identical before and after the upgrade. Research does not create financial transactions or attest that an owner checked current broker facts.

## Limits that remain

Verification: 258 backend tests, 17 frontend unit tests and five browser workflows passed. Type checking and the production web build passed. A live research cycle completed with 26 public findings, review of all eight holdings and four watch ideas. Public-stage estimated usage was US$0.60341350 and private-stage usage US$0.46442850, totaling US$1.067842; both final costs were recorded, with no unknown reservation. This is an operational validation, not a profitable trading result. The subsequent stricter material checks, relevance guards and risk-state corrections passed the final backend suite.

The completed report correctly distinguished verified current cash from missing historical flows, recognized the recorded purchase's cash movement, identified a confirmed empty order list, and retained the unresolved equity/management questions. No new broker orders, fills, position plans or statements were created. Existing original financial-row fingerprints remained unchanged.

There is no demonstrated after-cost advantage over the S&P 500. The cached trailing experiment underperformed its VFV comparator; the fixed-target alternative's apparent advantage is small, selected retrospectively and excludes API expenses. Neither is an exact live-policy backtest.

The live advisor and simulator still have separate regime, sizing, allocation and management implementations. A shared policy engine, point-in-time universes including delistings, untouched holdouts and prospective technical-only versus AI-assisted control books remain needed. Existing process counts distinguish ideas, decisions and fills but do not measure AI alpha.

Primary-source coverage is uneven. Search results and model-extracted facts can be wrong; retrieved URLs and self-reported checks are not independent document verification. Full immutable document bodies/hashes, contradiction resolution and point-in-time financial-data extraction remain further work. Failed or empty feeds never clear adverse-news risk.

Testing this month should establish reliable operation and collect forward evidence. A profitable month or a higher win rate cannot establish a durable edge. See [validation requirements](validation.md) before describing the strategy as validated.
