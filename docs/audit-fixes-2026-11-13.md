# Follow-up audit repairs - November 13, 2026

This implementation addresses the operational findings in [the November 12 audit](application-review-2026-11-12-followup.md). It improves how research becomes a reviewable decision and how results are measured. It does not establish a profitable strategy or change the investment policy to force more buys.

## Changes against the findings

| Audit finding | Implemented behavior |
| --- | --- |
| 1. Urgent management work absent from the queue | Separate management tasks appear for overrides, due reviews, triggers and missing mandates, including HOLD recommendations. The deployed account state yields three stock reviews and four crypto reviews. |
| 2. Prospective terms cannot be recorded | Append-only `ManagementAmendment` records store the owner's decision, purpose, horizon, stop basis, exit policy, target, rationale and review date. They preserve the original entry plan and never create an order, protective stop or fill. |
| 3. Impossible account pairs consume research | New-entry priority requires positive quantity in a structurally compatible account. VTI, VOO and VT no longer become priority purchases through prohibited crypto-account quantities. Holdings remain mandatory research subjects. |
| 4. Older news displaces current articles | Normalize publication timestamps, deduplicate canonical URLs and prioritize primary sources/current publications before bounding the brief. Retrieval time and publication age remain distinct. |
| 5. Available official identity evidence is not used | A bounded, free repair can retrieve up to three exact known sponsor URLs. It requires ticker, currency and venue evidence, and records the document hash, excerpt and actual verification time. It repairs identity only. |
| 6. Resolved dispositions omitted | Compact resolved issue dispositions accompany current account facts and original frozen notes in AI context. They do not reconstruct unknown transactions. |
| 7. Opaque narrative source IDs | Valid narrative source IDs render as safe clickable URLs. Unknown identifiers become visible unavailable-source gaps. Archived reports retain their source registry. |
| 8. Different blockers conflated | Readiness separates research, account, strategy, execution, management and historical limitations. A current management amendment can satisfy an old request without modifying the original report or waiving execution checks. |
| 9. Inconsistent advice freshness | Display validity follows actual account/session expiry and strategy version; mixed account validity is explicit. |
| 10. Scheduled failures hidden | The overview considers scheduled advice jobs and distinguishes refresh-only work. |
| 11. Corrected fill counted twice | The process scorecard excludes corrected ledger entries from effective fills and separately retains saved/corrected record counts. |
| 12. Crypto performance cannot progress | A separate append-only observed valuation series includes every holding, including small SHIB balances, using actual fresh quotes and dated FX. No historical price is invented. |
| 13. Repeated context and opaque progress | Paid private input shares benchmark context, omits repeated raw bars and summarizes feed diagnostics. Full evidence stays archived. Job logs expose public research, source repair, private analysis and validation stages with known cost. |

## Decision and measurement boundaries

Management writes use an account lock and stable review token. Changed policy, share activity and corrections require a fresh review; ordinary quote updates and unchanged confirmations do not invalidate an open form. Following an original plan is offered only when the required original terms exist. A possible-exit review stays open until a further owner decision. Dated retention terms can schedule a later review, but a new applicable trigger can reopen it.

Promised management stops are not recorded broker protection. Conservative admission reserves continue unless an actual working stop sufficiently covers the remaining holding, is confirmed and has not already been breached. Nothing in this work automatically sells a position, changes its cost basis or approves a recommendation.

Crypto observations record the actual capture time, price/retrieval times, each source, listing validation and current recorded quantities/cash. Historical-close and observed-quote series are never spliced. A new observed S&P comparison requires complete, comparable observations on two separate UTC dates. ETF-market-open observations remain visible but cannot create a comparison against an earlier ETF close. Corrected or late-recorded facts can invalidate affected observations without deleting their evidence. The free price/valuation refresh can collect new marks without an AI call.

## Verification and deployment

- Full backend suite before the final narrow parser/label corrections: **318 passed**.
- Final source-selection/document parser suite: **27 passed**, including PDF spacing artifacts and refetching an unsupported cached identity without altering the earlier observation.
- Final observed valuation/performance suites: **29 passed**, including intraday comparison withholding, all-holding coverage, fresh quote requirements, corrected state and external-flow handling.
- Final underlying-exposure/source-attribution regression: **1 passed**; the deployed mapping was also checked directly after restart.
- Frontend unit checks: **27 passed**. TypeScript and the production build passed again after the final original-plan choice correction.
- Browser workflows: **7 passed**, including saving dated management terms without creating a broker order/fill and resolving narrative source links.
- The live overview was checked separately using read-only browser access: all seven management tasks rendered, the new report displayed 62 HTTPS evidence links with no unresolved source IDs, an unavailable original-plan choice was hidden, and there were no page errors.

Database migrations `0005` and `0006` add immutable management amendments and observed valuations. The database was backed up before deployment; the dump and private verification evidence remain under ignored local backup/data directories. Ledger entries, fills, statements, original position plans and broker orders matched the predeployment financial fingerprints. Two new confirmations were independently entered by the owner during deployment; the original confirmations remained unchanged. No owner management decisions were fabricated.

Actual free sponsor-document checks confirmed listing identity for VFV, VEQT and XEQT. XEQT's PDF extracts the venue as `T oronto Stock Exchange`; the parser accepts that narrow spacing artifact while retaining all sponsor/ticker/currency/venue requirements. The old unsupported observation stays intact and a newly verified observation is appended. These checks do not assert complete issuer news, event coverage or permission to buy.

The existing queued job `5f515a93-5a29-40d2-b7dc-4c6993b66deb` was preserved and resumed on the deployed worker. No duplicate paid test job was started. It completed at 11:54 a.m. Eastern and published review `c0dc4b5c-08d9-48bc-8a29-24b1cd2bf398`.

| Live verification | Result |
| --- | --- |
| Held-position coverage | All eight holdings reviewed; eight HOLD and four WATCH actions |
| Separate readiness | Seven REVIEW_REQUIRED and five INFORMATIONAL; all twelve retain the six readiness categories |
| Public coverage | Five COMPLETE, five PARTIAL, fourteen MISSING; the fourteen missing entries are optional, not omitted holdings |
| Investable fund evidence | VEQT and XEQT both COMPLETE; VTI, VOO and VT remain OPTIONAL_WATCH |
| Source presentation | 356 archived source identities; thirteen narrative identities resolved into the compact report response |
| Public stage | 20 web calls; 187,062 input and 21,970 output tokens; US$0.801540 |
| Private stage | 110,751 input and 15,470 output tokens; US$0.431576 |
| Total | US$1.233116; 14 minutes 45 seconds; both usage records COMPLETED, with no unresolved request |
| Context processing | 360,978 paid-context bytes versus 521,347 archived-context bytes at preparation, approximately 30.8% smaller |
| Account validity | Stocks expire at the November 13 session close; crypto retains its separately recorded expiry |
| Measurement | First complete observed crypto valuation includes all four holdings, including SHIB; intraday S&P comparison is withheld |
| Financial records | Original financial fingerprints and confirmations match; no management decisions or broker orders were fabricated |

The private stage used fewer input tokens than the previous review's 134,858, but the researched universe and returned evidence also changed; this is not an isolated token-efficiency experiment. The result still recommends no new purchases. Valid source coverage does not remove cash, concentration, management or execution constraints.

The completed run also exposed a source-metadata defect: VEQT's global-exposure mapping cited BlackRock's XEQT page. The mapping now cites each supported fund's own verified official source, including separate Vanguard pages/documents for VEQT and VT. Related US-market mappings received the same correction. The SPY/VTI/VT risk proxies, regime calculations and home-bias caveat remain the same. The already published review and its recorded gap are preserved; future contexts use the corrected sources.

The API, web, worker and PostgreSQL passed health checks after deployment, and the worker heartbeat resumed. The isolated test stack was removed without touching the production database volume. Private reproducible verification is saved under ignored `local-data/audit-fixes-2026-11-13/`.

## Remaining strategy validation

The saved limits remain US$100/month and US$4/job, with advisory weekday pacing and a weekday 4:45 p.m. Eastern schedule. More budget is not required to close these workflow defects.

Missing historical billing FX, unresolved API charges and allocation of shared research costs still prevent an all-in account advantage from being asserted. Account measurement windows and reporting-currency FX must align before a consolidated return is meaningful. Missing history can continue to block technical entries even when current holdings can be valued.

The historical simulator still shares only part of the live policy. A common implementation of the remaining regime/sizing/allocation/management rules and prospective technical-only, regime-assisted and AI-assisted control books remain outstanding. Functional tests, additional sources and a short favorable account window cannot prove an after-cost advantage over the S&P 500. See [validation requirements](validation.md).
