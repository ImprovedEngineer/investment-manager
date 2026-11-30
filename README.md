# Stock Advisor

A local investing workspace centered on one Overview: run a cycle, review its plan and work through everything that needs you.

1. Open the **Portfolio** tab to add accounts (TFSA, RRSP, investment or crypto; any broker; CAD/USD cash). Enter current holdings and cash with a dated snapshot. Unknown cost basis can stay blank.
2. Press **Run cycle** for all accounts or one selected account. The advisor refreshes market evidence, screens opportunities and returns a plan.
3. Work through **Needs attention** on Overview. Actions start as compact rows. Select one to open its form; all outstanding account checks, questions, decisions and execution follow-ups stay together. Saving shared account/evidence checks refreshes dependent tickets automatically.
4. Approve or decline proposed trades. Hold and watch ideas remain in the report without extra approval chores. Detailed research is available when needed.
5. Place orders at your broker and record actual executions inline, including partial fills, fees and foreign settlement. Approval alone never changes holdings. Recorded orders remain visible while waiting at the broker.

Overview contains compact totals, the advisor and current actions. **Portfolio**, **Watchlist** and **History** have their own tabs. History is a read-only record of previous cycles, transactions, snapshots, orders and decisions; all responses and corrections open on Overview. The interface defaults to a neutral charcoal theme, with a light-mode toggle.

Every AI stage uses **gpt-6.1-sol with high reasoning**. Settings also permits extra high or maximum reasoning. Run on demand or schedule one weekday cycle; all brokerage trades require your manual action.

## Start

Docker Desktop with Linux containers and Compose is the only runtime prerequisite.

```powershell
.\scripts\setup.ps1
# Edit .env to set OPENAI_API_KEY. Do not commit or share it.
docker compose up -d --build
```

Open http://localhost:3000. Only the loopback web port is published. API, worker and PostgreSQL communicate on the Docker network. Existing data survives image rebuilds and normal restarts.

New installs default to US$100/month and US$4 per job. Saved Settings control an existing install; `.env` supplies initial defaults. Paid research runs Monday–Friday in America/New_York. Daily pacing can be enforced or advisory; this testing month uses advisory pacing and may consume the monthly allowance early. Both research stages and uncertain outcomes share the job/monthly ceilings. Provider token counts improve reservations, with a conservative fallback. Costs are estimates, not an external billing cap. Interrupted paid calls remain reserved for review and are never replayed automatically.

## Maintain

```powershell
.\scripts\test.ps1
.\scripts\backup.ps1
```

Run `.\scripts\backtest.ps1` for historical technical-rule research. Saved reports are available in History > Cycles; the November 5 report compares trailing-4ATR and fixed-2R exits with VFV, including fees, drawdowns and cost sensitivity.

Tests use a separate disposable database with no OpenAI key. Backups and source archives are sensitive and Git-ignored. Never run `docker compose down -v` on your live stack.

- [Strategy](docs/strategy.md): selective entries, portfolio allocation, crypto and risk rules.
- [Architecture](docs/architecture.md): service and data boundaries.
- [Operations](docs/operations.md): snapshots, transactions, orders, backup and recovery.
- [Sources](docs/sources.md): provenance, limitations and API references.
- [Validation](docs/validation.md): verification of this iteration.

The former Markdown/CLI runtime is removed. Immutable database migrations, historical source records, frozen entry plans and financial history remain preserved. Current and future account balances should come from your actual statements; no crypto or RRSP balance is assumed.
