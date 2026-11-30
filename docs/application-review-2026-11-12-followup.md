# Application audit after the latest runs — November 12, 2026

The foundation repairs improved reliability and accounting interpretation. The main remaining weakness is the path from research to a completed decision: urgent management questions are not actionable queue items, legitimate source gaps are not repaired efficiently, and research is sometimes directed at impossible trades. More API allowance is not the current bottleneck.

This audit is read-only. It inspected eight published reviews, the latest twenty jobs including failures, their stored public responses and private contexts, recommendation/decision history, current account state, source health, performance records and current application code. Primary-source spot checks were also performed. No settings, trades, financial facts or research jobs were changed. The main comparison is the latest three published reviews; older runs provide recurrence evidence rather than an independent strategy experiment.

The local snapshot was captured at **12:03 p.m. Eastern on November 12**. Its SHA-256 is `55ae6c2446cbf8a3f23c3a106fa04b84eb60500a413152762dfa3c5e292c6e35`. Private raw evidence and reproducible analysis remain under ignored `local-data/audit-2026-11-12-followup/`; they should not be published.

## What the recent runs actually did

Times below are America/New_York. Cost is application-estimated USD from recorded provider usage, including both stages for each listed job.

| Completed | Run prefix | Web calls | Runtime | Cost | Published actions | Normalized public coverage |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Nov 12, 11:50 a.m. | `d48e8e6e` | 20 | 14m 40s | $1.374206 | 8 HOLD, 4 WATCH | 6 COMPLETE, 7 PARTIAL, 11 MISSING |
| Nov 12, 11:14 a.m. | `8d03a987` | 12 | 13m 46s | $1.067842 | 8 HOLD, 4 WATCH | 1 COMPLETE, 12 PARTIAL, 11 MISSING |
| Nov 11, 5:07 p.m. | `27b5cbf2` | 12 | 22m 01s | $0.993797 | 1 SELL, 7 HOLD, 5 WATCH | 24 PARTIAL |

The two November 12 contexts each retain 24 instruments, while paid public research concentrates on 13. MISSING coverage for the eleven optional instruments does not mean eleven holdings were omitted. All eight holdings were reviewed.

The 20-call run produced **33 retained findings versus 25**, and rates/macro coverage became COMPLETE. CVE, MDA and CP reached COMPLETE public coverage, together with VTI, VOO and VT. Politics/geopolitics and sector rotation stayed PARTIAL. Those improvements have value, but the US-fund prioritization defect below consumed part of the additional effort.

Cost increased **28.7%**. The public and private AI stages took approximately 8m 36s and 5m 28s, compared with 6m 14s and 4m 14s in the earlier run. Faster cached data preparation hides some of that increase in the overall runtime. No truncation or unknown billing outcome occurred in the latest run; its public output used 27,025 of the 32,768-token ceiling. This is not evidence that the output limit currently needs raising.

Every one of the **95 published actions across the eight inspected successful reviews is INCOMPLETE**. The latest twelve contain eleven MEDIUM-quality actions and one LOW-quality action. This is a symptom of unfinished evidence and decision workflows, not proof that more buys or lower risk limits would improve returns.

November spending was **US$8.02125325**, with **US$91.97874675 remaining** and no unresolved usage reservations at capture. The saved limits are US$100/month and US$4/job, with advisory weekday pacing and a 20-call search ceiling.

## Highest-priority findings

### 1. Urgent management work disappears from Needs attention

The latest summary explicitly prioritizes CVE/MDA stop exceptions and CP's reached fixed exit. These are HIGH-priority HOLD decisions, not new order tickets. The current queue nevertheless computes **zero tasks**: both accounts are confirmed, there are no unresolved Issue rows or working orders, and all twelve recommendations are HOLD/WATCH.

`buildQueue` excludes every non-trade recommendation. Separately, `management_state` sets `requires_resolution` only when a trigger exists and the position is not overridden. All three active stock positions are `OVERRIDE_REVIEW`, but none creates a queue obligation. This allows the interface to present an empty attention list while the report says urgent work remains.

**Repair:** add durable management-review tasks independent of trade tickets. An active override can suppress an automatic exit proposal while still requiring a dated review. Each task needs its reason, current governing decision, due/review date and explicit completion state. Resolving it must not assert an order or fill.

**Acceptance:** the latest captured state produces three visible stock-management reviews without manufacturing SELL orders; completing a dated decision closes or schedules the corresponding task and survives subsequent daily runs.

References: `apps/web/lib/work-queue.ts:137–151`; `apps/api/app/services/management.py:126–139`; `portfolio.py:818,890`.

### 2. The application asks for prospective management terms it cannot structurally record

Successive reviews request a retention mandate, horizon, amended exit terms or approved prospective protection. The current override endpoint accepts only `active` and a free-text reason. It preserves the immutable original plan, but has no structured successor management policy. Writing an explanation therefore cannot reliably establish the stop basis, review threshold, fixed exit, duration or next review that the model requests.

**Repair:** retain the original entry record and add explicitly approved, versioned management amendments linked to the position lifecycle. Separate owner policy, broker protection and actual execution. Include purpose, horizon, stop/exit semantics, review conditions, rationale and effective/review dates. A new AI report must read the current amendment as authoritative without rewriting history.

**Acceptance:** an owner can formally retain an overridden holding under dated terms, and the next run distinguishes that completed decision from an unresolved historical stop event.

Reference: `apps/api/app/routes/accounts.py:105–130`; `apps/api/app/services/management.py:43–146`; the override form and frozen-plan display.

### 3. Research admission mistakes prohibited crypto-account quantities for investable opportunities

In the latest context, VTI, VOO and VT are `NEW_ENTRY`, so they enter HIGH-priority public research. Their TFSA maximum quantities are all zero. Their only positive quantities are tiny fractional amounts in the crypto account: approximately 0.00538263, 0.00288458 and 0.01285465 respectively. That same account's admission checks explicitly prohibit stocks and ETFs.

The prioritizer tests only whether any account has `maximum_quantity > 0`. The sizing engine correctly returns blockers, but computes a hypothetical positive quantity even for a structurally ineligible account. Those three funds consequently received COMPLETE research although none could be bought in an eligible account. VEQT/XEQT, which have potentially fundable TFSA quantities, remained PARTIAL.

**Repair:** expose structured admission reasons and distinguish permanent account incompatibility and zero economic capacity from remediable research/execution checks. Require a positive quantity in a structurally eligible account before expensive new-entry research. Do not use `eligible == false` alone, because missing research is exactly what some research should resolve.

**Acceptance:** the captured crypto account cannot promote an equity idea; current held assets remain mandatory; genuinely fundable ideas with missing material evidence retain research priority.

References: `apps/api/app/services/research.py:681–701`; account restrictions and quantity calculation in `risk.py`.

### 4. Newer retrieved news is displaced by older articles

News observations are inserted sequentially. Dossiers then sort by retrieval timestamp descending, retain twelve source records, and the public brief takes the first four eligible leads. This makes ingestion order influence news priority rather than publication date, relevance or materiality.

The latest VOO brief forwards four November 11 articles and omits all four available November 12 articles, published at 00:03, 04:43, 12:05 and 14:31 UTC. VTI forwards October 28–November 2 items while omitting November 4–7 items. VT forwards September 3–October 12 items. Many are generic index-investing commentary rather than issuer/fund notices.

**Repair:** normalize and rank publication/event timestamps, relevance, source type and materiality before applying per-source caps. Reserve room for primary issuer releases and current adverse events; retain older still-material facts deliberately. Retrieval recency and publication recency need separate fields. A freshly checked feed with old articles is not a recent-news clearance.

**Acceptance:** a deliberately reversed insertion order forwards the same current relevant leads, and the four newer VOO items are not lost merely because older results were inserted later.

References: `apps/api/app/services/market.py` news insertion loop; `research.py:461–485,170–186`; `feeds.py:106–119`.

### 5. Available identity evidence is not reliably handed to material checks

The latest public model returned identity PASS claims citing specific VFV, VEQT and XEQT PDFs that were not in the provider's actual retrieved-source trace. The backend correctly downgraded those checks to UNKNOWN. This was not source-registry truncation: the corresponding URLs also fail matching against the full 312-URL tool trace.

For example, both Vanguard product pages were retrieved and supported factual findings, but the model bound identity checks to different, unretained ETF Facts PDFs. A fresh audit retrieval successfully opened the [VFV ETF Facts](https://fund-docs.vanguard.com/VFV_SnP_500_Index_ETF_ETF_9563_EN_FACTS.pdf) and [VEQT ETF Facts](https://fund-docs.vanguard.com/VEQT_All_Equity_ETF_Portfolio_ETF_9692_EN_FACTS.pdf); each identifies its ticker, TSX listing and CAD trading currency. This confirms an available source-repair opportunity, not proof that the earlier model actually read those PDFs.

**Repair:** maintain dated, source-backed issuer/listing identity facts; bind checks to genuinely retained evidence; use a targeted public-source repair pass for unresolved material checks before private synthesis. Refresh stable identity facts when their version or listing changes, rather than rediscovering them as an unbounded daily task. Retain strict provenance validation.

**Acceptance:** an accessible identity document can close a named identity gap through recorded retrieval and support; a model-printed URL alone still cannot pass it. A retrieval outage remains visible instead of being treated as safety.

References: `apps/api/app/services/research.py:228–295`; `citations.py:30–80`; raw versus normalized public coverage in run `d48e8e6e`.

## Other concrete defects and processing gaps

### 6. Resolved current-state dispositions are omitted from AI context

All five legacy Issue records were resolved November 5, with explicit distinctions between authoritative current holdings/costs and preserved unknown history. The current overview sends only unresolved Issues. The latest review therefore receives original frozen notes without those dispositions and again asks for execution-cost/current-average-cost reconciliation.

Some historical unknowns genuinely remain; the old resolutions did not approve new sales or renew all overrides. Nevertheless, confirmed current CVE basis should not repeatedly become an unclassified pretrade chore merely because the original execution price differs. Include compact resolved dispositions and an authority map, and classify unrecoverable history as a performance limitation unless it is material to the specific proposed action.

Reference: `apps/api/app/services/portfolio.py:967`; `research.py:build_context`; resolved `Q-CVE-COST`, protection and override records.

### 7. Macro/geopolitical citations are opaque in the report

The latest market assessment contains fourteen inline `s_...` identifiers. Every one is present in its 358-entry registry; this audit found no invented ID in that sample. However, URL decoding only handles structured action evidence and watch notes. The market paragraph is rendered as plain text, leaving the owner with opaque identifiers rather than usable source links. Free-text narrative citations also bypass backend citation validation.

Use typed market claims or validated narrative references resolved through the registry and rendered as links. Preserve the distinction between the observed event and inferred business impact. Unknown references should produce a visible gap.

References: `apps/api/app/services/research_contracts.py:99–121`; `apps/web/features/cycle-report.tsx:19`; `research.py:validate_output`.

### 8. Research, owner decisions, execution readiness and historical limitations are conflated

All 95 inspected published actions are INCOMPLETE, including the latest CVE/MDA/CP HOLDs whose public checks are COMPLETE. Their remaining requirements mix owner decisions, current spreads, historical facts and genuinely missing research. The backend's informational HOLD eligibility can be true while that action remains research-INCOMPLETE and the queue is empty.

The status is therefore a poor guide to what improved or who can complete the next step. Split gap types into material research, current account fact, strategy/capacity restriction, management decision, execution check and historical limitation. Attach an owner, supported workflow, completion evidence and appropriate blocking scope. This is a workflow change, not permission to waive missing evidence.

References: `apps/api/app/schemas.py:ActionOutput`; `research.py:validate_output`; `risk.py:validate`; current action missing-information arrays.

### 9. Plan freshness still uses the old twelve-hour rule in one UI component

The backend now expires advice at the relevant session close. The Overview still decides whether to show Today's plan using `created_at + 12h`. The latest review was created at 11:50 a.m. Eastern with stock advice expiring at 4:00 p.m.; its banner can remain fresh until 11:50 p.m. Conversely, a new postmarket review can lose its fresh label before the next open while its advice remains valid.

Use the relevant advice/session validity and account scope for the display. Backend expiry checks remain separate and should continue to prevent approval of expired advice.

Reference: `apps/web/components/workspace.tsx:217–218,416–419`.

### 10. Scheduled failures are not included in the main failure banner

Overview selects only `ADVISOR_RUN` when choosing the latest job failure. DAILY_ANALYSIS failures can therefore be hidden behind a successful earlier manual run. November 10's daily budget failure is a concrete historical example; the filtering defect remains in current code even though the budget settings have since changed.

Choose the latest relevant job that can produce portfolio advice, distinguish refresh-only jobs, and show failed or skipped scheduled work with its actual cause. Include a scenario where the latest manual review succeeded but the subsequent scheduled analysis failed.

Reference: `apps/web/components/workspace.tsx:212–215,410–413`.

### 11. The process scorecard counts a corrected fill as another execution

The scorecard reports two fills, but one links to a corrected ledger entry and the other is its valid replacement. Portfolio accounting excludes the correction correctly. The scorecard queries every Fill row without the equivalent filter, so it overstates effective executions and would also distort recommendation-linkage counts in cases with corrected linked fills.

Exclude corrected ledger entries from effective-fill metrics, or explicitly separate saved records, corrections and effective executions. Do not change immutable originals.

Reference: `apps/api/app/services/performance.py:372,391–392`; captured Fill/Ledger/correction relationship and current scorecard.

### 12. Crypto performance has no usable prospective measurement series

The TFSA has four valid closing marks. Crypto has zero: every stored crypto valuation is incomplete/null. SHIB-CAD has no historical bars, so historical whole-account valuation cannot complete even though other crypto series and current delayed quotes exist. This prevents crypto and consolidated S&P comparisons from advancing.

Obtain a valid, dated historical mark from a suitable source, or establish a new prospective boundary using genuinely observed whole-account prices and an explicit valuation convention. Do not invent an old SHIB price, silently forward-fill it, omit a holding from NAV or manufacture historical FX. Provide an operational measurement-health task rather than leaving N/A indefinitely unexplained.

References: `apps/api/app/workers/runner.py:44–91`; `services/performance.py:47–57,213–234`; source/history-gap records and snapshots.

### 13. Context size and long-stage progress need further work

The latest private context is about **437 KB**, up from 416 KB in the earlier November 12 run and 288 KB on November 11. It repeats approximately 48 KB of source-health detail, 46 KB of recent bars, 28 KB of market context plus another 29 KB of screen data containing repeated market context, and a 60 KB source registry. Private input was 134,858 tokens versus 128,788 earlier.

Normalize shared benchmark context once, summarize health for the decision, retain full diagnostics in the archive, and send incremental evidence and named unresolved questions. Do not truncate claims mid-sentence or conceal gaps. There is no observed provider-cache saving to claim: the inspected public traces reported zero cached input tokens.

The latest job also has one generic AI progress label covering both an 8m 36s public stage and a 5m 28s private stage. Record stage completion, source-gap closure, known cost and validation progress so a long active review does not appear frozen. No automatic paid retries should be added.

References: `research.py:build_context,dossier,run_portfolio`; `apps/api/app/workers/runner.py:164–171`; latest context and JobLogs.

## What is working, and why no buys is not automatically a defect

The latest report correctly honors the new confirmations at approximately 11:35 a.m. Eastern. Both accounts have verified cash, quantities and empty order lists. The current confirmed-equity fields are null; the earlier C$9,506.80 total is correctly treated as an older unsynchronized observation. **The former 6.22% mismatch is not a current unresolved account problem.** The report also recognizes the recorded purchase's cash movement, reviews every holding, respects human rejections and distinguishes CP's fixed exit from a discretionary new 2R review.

There are economic constraints independent of the research defects:

- TFSA cash is C$182.72. Under its configured whole-share rule, that does not buy one VFV at the run's C$192.90 reference.
- Active exposure is approximately 25.39% versus the 20% reference. The minimum reserve for overridden/unprotected stocks is approximately 5.08% of TFSA value versus the 4% aggregate limit. This is a conservative admission reserve, not a predicted maximum loss or an automatic sale instruction.
- DSG and WCN are the two qualified technical setups, but both have zero maximum admitted quantity under current capacity. WCN is also above available whole-share cash.
- Crypto cash is C$2.93 and crypto exposure is approximately 16.15%, above the 15% reference for new additions.
- VEQT and XEQT are potentially affordable core alternatives, with calculated TFSA quantities of two and three. They still need real source/execution checks and an intentional exposure decision. A cheaper unit price does not make a different portfolio mandate interchangeable with an S&P 500 fund.

The live EvidenceCheck table contains **zero records**. Independent price/spread/event checks are therefore a real remaining execution requirement, not merely repetitive AI wording. Research readiness and final execution confirmation should be tracked separately.

The latest public review contains substantive issuer and macro facts. Spot checks against [MDA's filed Q3 release](https://www.sec.gov/Archives/edgar/data/1857047/000110465926122961/tm2628958d1_ex99-5.htm), [Cenovus's NCIB renewal](https://www.sec.gov/Archives/edgar/data/1475260/000147526026000043/a2026-11x09ncibrenewal.htm), sponsor documents and [Bank of Canada policy-rate data](https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/) supported the sampled claims. This audit did not find a fabricated major financial fact in its sample. That does not validate every claim: the latest trace contains ten searches and ten opens, with only nine of 34 raw finding URLs explicitly opened. Search extracts can be substantive, so an unopened URL alone is not evidence of fabrication. Retained immutable page bodies and document hashes remain necessary for stronger point-in-time verification.

## Can the application demonstrate S&P outperformance yet?

The valid TFSA window is November 6–11, four closing observations: approximately **+4.58% versus VFV +4.19%**, a **+0.39 percentage-point gross difference**, or about **C$37.84** of matched benchmark wealth. These are account returns, not proof of AI-generated alpha. The positions largely predate the latest reviews. All-in benefit remains unavailable because shared API expenses and historical billing-currency FX are not allocated sufficiently. Crypto and combined returns are unavailable.

The historical simulator still does not implement the full current live regime, sizing, allocation, management and research process. Forward technical-only versus AI-assisted control books are not present; `ai_veto_effect` and simulated-profit fields remain null. Existing process counts do not measure missed opportunities or the incremental value of the news review.

A short favorable account window, more source retrieval or all functional tests passing cannot establish a durable after-cost advantage. Preserve the stronger accounting and provenance controls while making the investing hypothesis and evaluation genuinely testable.

## Recommended implementation order

1. **Close the management workflow.** Add typed review tasks, versioned prospective amendments and resolved-disposition context. Separate historical limitations from actionable current questions. This resolves the largest repeated decision loop.
2. **Repair research selection.** Exclude structurally impossible account/instrument pairs, fix news ordering and retain material primary events. Use targeted source-gap repair for fund identity and other named checks.
3. **Make evidence/status visible.** Resolve market citations, split gap categories, unify session validity, expose scheduled failures and stage progress, and correct effective-fill counts.
4. **Make measurement continuous.** Establish valid crypto measurement boundaries and explicit historical billing-FX/shared-cost treatment. Withhold unsupported history.
5. **Freeze and test one policy.** Share the remaining live/simulator rules and begin prospective technical-only, regime-assisted and AI-assisted controls before increasing complexity or interpreting account gains as strategy alpha.

Keep the current US$100/month and US$4/job ceilings while testing these changes. The observed budget is sufficient for the present daily pattern. Optimize which questions are answered and how decisions are completed before increasing it again.

Reproduce the stored run metrics with `python local-data/audit-2026-11-12-followup/analyze.py`. The exporter uses a repeatable-read, read-only database transaction. No paid advisor run was started for this audit, and no implementation change was deployed.
