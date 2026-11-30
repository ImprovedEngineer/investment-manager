"use client";
import type { Account, Holding, Portfolio } from "@/types";
import { money, percent, stamp } from "@/lib/api";
import { Holdings } from "./holdings";
import type { Task } from "@/lib/work-queue";
export function AccountsPanel({
  portfolio,
  openTask,
  inspect,
  refreshValuation,
}: {
  portfolio: Portfolio;
  openTask: (task: Task) => void;
  inspect: (h: Holding) => void;
  refreshValuation?: (a: Account) => void;
}) {
  const action = (
    account: Account,
    kind:
      | "edit-account"
      | "snapshot"
      | "transaction"
      | "broker-order"
      | "import"
      | "correction",
    title: string,
  ) => openTask({ id: kind + ":" + account.account_id, kind, account, title });
  return (
    <section className="accounts-panel" id="accounts">
      <div className="support-body">
        <div className="section-heading">
          <p className="muted">
            Account records, holdings and account management.
          </p>
          <button
            className="secondary"
            onClick={() =>
              openTask({
                id: "add-account",
                kind: "add-account",
                title: "Add an account",
              })
            }
          >
            Add account
          </button>
        </div>
        {portfolio.performance_summary && (
          <details>
            <summary>
              S&amp;P 500 measurement and research costs
            </summary>
            <p className="muted">{portfolio.performance_summary.reason}</p>
            <p>
              API costs this month: {money(portfolio.performance_summary.api_cost_usd, "USD")}
              {portfolio.performance_summary.unresolved_api_requests > 0 &&
                `; ${portfolio.performance_summary.unresolved_api_requests} requests still have an unknown final cost`}
              .
            </p>
            <p className="muted">{portfolio.performance_summary.cost_reason}</p>
            <p>
              Saved buy/add ideas: {portfolio.performance_summary.decision_scorecard.proposed_buy_actions}
              {" / "}{portfolio.performance_summary.decision_scorecard.eligible_buy_actions} eligible
              {" / "}{portfolio.performance_summary.decision_scorecard.blocked_buy_actions} blocked.
              {" "}Effective fills: {portfolio.performance_summary.decision_scorecard.fills_recorded}
              {" / "}{portfolio.performance_summary.decision_scorecard.fills_linked_to_recommendation} linked to recommendations.
            </p>
            {!!portfolio.performance_summary.decision_scorecard.corrected_fill_records && <small>{portfolio.performance_summary.decision_scorecard.corrected_fill_records} corrected fill records excluded from execution counts.</small>}
            <small>{portfolio.performance_summary.decision_scorecard.reason}</small>
          </details>
        )}
        {portfolio.accounts.map((a) => (
          <div className="account-row" key={a.account_id}>
            <div className="account-line">
              <div>
                <h3>{a.account_name}</h3>
                <small>
                  {a.account_type} / {a.broker || "Broker not specified"} /{" "}
                  {a.currency}
                </small>
              </div>
              <div>
                <strong>{money(a.market_value, a.currency)}</strong>
                <small>Cash {money(a.cash, a.currency)}</small>
              </div>
            </div>
            <div className="account-tools">
              <button
                className="secondary"
                onClick={() => action(a, "snapshot", "Update account balances")}
              >
                Update balances
              </button>
              <button
                className="secondary"
                onClick={() =>
                  action(a, "transaction", "Record confirmed activity")
                }
              >
                Record activity
              </button>
              <details>
                <summary>More account tools</summary>
                <div className="utility-links">
                  <button
                    onClick={() =>
                      action(a, "edit-account", "Edit account details")
                    }
                  >
                    Edit account
                  </button>
                  <button
                    onClick={() =>
                      action(a, "broker-order", "Record a working broker order")
                    }
                  >
                    Record a broker order
                  </button>
                  <button
                    onClick={() =>
                      action(a, "import", "Import confirmed transactions")
                    }
                  >
                    Import CSV
                  </button>
                  <button
                    onClick={() =>
                      action(a, "correction", "Correct a transaction")
                    }
                  >
                    Correct a record
                  </button>
                  {a.holdings.map((h) => (
                    <button
                      key={h.symbol}
                      onClick={() =>
                        openTask({
                          id: "override:" + a.account_id + ":" + h.symbol,
                          kind: "override",
                          account: a,
                          symbol: h.symbol,
                          title: "Review " + h.symbol + " management",
                        })
                      }
                    >
                      Manage {h.symbol}
                    </button>
                  ))}
                </div>
              </details>
            </div>
            <details open>
              <summary>Holdings and account history</summary>
              <small>Last confirmed {stamp(a.confirmed_at)}</small>
              <Holdings holdings={a.holdings} onSelect={inspect} />
              {a.warnings.map((w, i) => (
                <p className="muted" key={i}>
                  {w}
                </p>
              ))}
              <AccountPerformance account={a} />
              {a.performance.measurement_health && refreshValuation && <button className="secondary" onClick={() => refreshValuation(a)}>Refresh prices and valuation</button>}
              <ValueHistory account={a} />
            </details>
          </div>
        ))}
      </div>
    </section>
  );
}
export function AccountPerformance({ account }: { account: Account }) {
  const p = account.performance;
  if (!p.benchmark_symbol) return <p className="muted">{p.reason}</p>;
  return (
    <section aria-label={`${account.account_name} performance against S&P 500`}>
      <h4>Against the S&amp;P 500 · {p.benchmark_symbol} · {account.currency}</h4>
      {p.measurement_health && <div className="checks">
        <strong>Measurement: {p.measurement_health.status.toLowerCase().replaceAll("_", " ")}</strong>
        <p>{p.measurement_health.next_step}</p>
        {!!p.measurement_health.missing_history_symbols?.length && <p>Missing historical prices: {p.measurement_health.missing_history_symbols.join(", ")}. New observed valuations remain separate from unavailable past prices.</p>}
        {p.measurement_health.latest_observed_at && <p>Latest actual observation {stamp(p.measurement_health.latest_observed_at)}; {p.measurement_health.comparable_observed_marks || 0} comparable daily boundaries recorded.</p>}
        {p.measurement_health.blockers?.map((blocker, index) => <p key={index}>{blocker}</p>)}
        <small>{p.measurement_health.convention}</small>
      </div>}
      {p.from_at && p.through_at && p.valuation_method === "OBSERVED_QUOTES" ? (
        <p className="muted">Observed-price window: {stamp(p.from_at)} to {stamp(p.through_at)}.</p>
      ) : p.from_date && p.through_date ? (
        <p className="muted">Measurement window: {p.from_date} to {p.through_date}.</p>
      ) : (
        <p className="muted">Waiting for two complete valuations in the current measurement window.</p>
      )}
      <div className="table-scroll">
        <table>
          <thead><tr><th>Measure</th><th>Account</th><th>S&amp;P 500 ETF</th></tr></thead>
          <tbody>
            <tr><td>Time-weighted return</td><td>{percent(p.twr)}</td><td>{percent(p.benchmark_return)}</td></tr>
            <tr><td>Ending value, matched funding</td><td>{money(p.ending_value, account.currency)}</td><td>{money(p.benchmark_value, account.currency)}</td></tr>
            <tr><td>Observed return drawdown</td><td>{percent(p.observed_max_drawdown)}</td><td>{percent(p.benchmark_observed_max_drawdown)}</td></tr>
          </tbody>
        </table>
      </div>
      <p>
        Difference from S&amp;P 500: <strong>{money(p.opportunity_gap, account.currency)}</strong>.
        {" "}After API costs: <strong>{money(p.all_in_opportunity_gap, account.currency)}</strong>.
      </p>
      <p className="muted">{p.reason}</p>
      <details>
        <summary>Funding, costs and measurement limits</summary>
        <p>Starting capital {money(p.starting_value, account.currency)}; net external funding {money(p.net_external_flows, account.currency)}; broker gain {money(p.broker_gain, account.currency)}.</p>
        {p.costs && <>
          <p>Account research {money(p.costs.account_api_usd, "USD")}; shared research total {money(p.costs.shared_api_usd, "USD")} for this window.</p>
          <p>{p.costs.reason}</p>
          {(p.costs.unresolved_account_requests + p.costs.unresolved_shared_requests > 0) && <p>Some API requests still have an unknown final cost.</p>}
        </>}
        <p>{p.benchmark_method}</p>
        {p.limitations?.map((limitation) => <p key={limitation}>{limitation}</p>)}
      </details>
    </section>
  );
}
function ValueHistory({ account }: { account: Account }) {
  const available = account.performance.valuation_method === "OBSERVED_QUOTES"
    ? account.performance.observed_history || [] : account.performance.history;
  const marks = available.filter(
    (m) => m.complete && m.value !== null && m.in_measurement_window !== false,
  );
  if (marks.length < 2) return null;
  const values = marks.map((m) => Number(m.value)),
    lo = Math.min(...values),
    hi = Math.max(...values),
    range = hi - lo || 1;
  const points = values
    .map(
      (v, i) =>
        `${6 + (i * 488) / (values.length - 1)},${74 - ((v - lo) / range) * 60}`,
    )
    .join(" ");
  return (
    <details>
      <summary>Recorded valuations</summary>
      <svg
        className="value-history"
        viewBox="0 0 500 84"
        role="img"
        aria-label={`Recorded ${account.currency} account values`}
      >
        <polyline
          points={points}
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        />
      </svg>
      <small>
        {marks[0].date} to {marks.at(-1)?.date} / {account.currency}. Deposits
        and withdrawals affect these values.
      </small>
    </details>
  );
}
