"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, money, stamp } from "@/lib/api";
import type { Account, ActivityRecord, Run } from "@/types";
import { CycleReport } from "./cycle-report";
import { TradeRecord } from "./trade-record";
export function History({
  accounts,
  accountId,
}: {
  accounts: Account[];
  accountId: string;
}) {
  const [tab, setTab] = useState("runs");
  const [scope, setScope] = useState(accountId);
  const runs = useQuery({
    queryKey: ["runs"],
    queryFn: () => api<Run[]>("runs"),
  });
  const reports = useQuery({
    queryKey: ["backtests"],
    queryFn: () =>
      api<{
        id: string;
        period: { start: string; end: string };
        validation?: {
          status: string;
          live_policy_supported: boolean;
          note: string;
          policy_gaps: { code: string; description: string }[];
        };
      }[]>(
        "backtests",
      ),
    enabled: tab === "runs",
  });
  const records = useQuery({
    queryKey: ["history", tab],
    enabled: tab !== "runs",
    queryFn: async () => {
      if (tab === "events")
        return (await api<{ events: ActivityRecord[] }>("activity")).events;
      if (tab === "orders")
        return (await api<{ orders: ActivityRecord[] }>("orders")).orders;
      return api<ActivityRecord[]>(tab === "archives" ? "legacy" : tab);
    },
  });
  const visible = records.data?.filter(
    (r) => !scope || !r.account_id || r.account_id === scope,
  );
  const cycles = runs.data?.filter(
    (r) => !scope || r.result.actions?.some((a) => a.account_id === scope),
  );
  return (
    <div className="history-body">
      <div className="history-controls">
        <div className="history-tabs" aria-label="History view">
          {[
            ["runs", "Cycles"],
            ["transactions", "Transactions"],
            ["statements", "Snapshots"],
            ["orders", "Orders"],
            ["events", "Decisions"],
            ["archives", "Source archive"],
          ].map(([key, label]) => (
            <button
              className={tab === key ? "selected" : ""}
              key={key}
              onClick={() => setTab(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <select
          aria-label="History account"
          value={scope}
          onChange={(e) => setScope(e.target.value)}
        >
          <option value="">All accounts</option>
          {accounts.map((a) => (
            <option key={a.account_id} value={a.account_id}>
              {a.account_name}
            </option>
          ))}
        </select>
      </div>
      {(runs.error || records.error || reports.error) && (
        <p role="alert">
          {(runs.error || records.error || reports.error)?.message}
        </p>
      )}
      {tab === "runs" ? (
        <>
          {reports.data && reports.data.length > 0 && (
            <details className="backtest-links">
              <summary>Historical research simulations</summary>
              <p className="muted">Historical results do not establish that the current live strategy beats the S&amp;P 500.</p>
              {reports.data.map((r) => (
                <div key={r.id}>
                  <p>
                  <a
                    href={`/api/backtests/${encodeURIComponent(r.id)}/report`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {r.period.start} to {r.period.end}
                  </a>
                  {" / "}{r.validation?.status.replaceAll("_", " ").toLowerCase() || "legacy unverified"}
                  </p>
                  <small>{r.validation?.note || "The simulation has no verified mapping to the current live policy."}</small>
                  {r.validation && r.validation.policy_gaps.length > 0 && (
                    <details>
                      <summary>Strategy validation gaps</summary>
                      {r.validation.policy_gaps.map((gap) => <p key={gap.code}>{gap.description}</p>)}
                    </details>
                  )}
                </div>
              ))}
            </details>
          )}
          {runs.isPending ? (
            <p className="empty" role="status">
              Loading cycles...
            </p>
          ) : cycles?.length ? (
            cycles.map((r) => (
              <details key={r.id} className="history-row">
                <summary>
                  <span>
                    {stamp(r.created_at)}
                    <small>
                      Advisor cycle / {r.reasoning_effort} reasoning
                    </small>
                  </span>
                  <span className="record-tag">Report</span>
                </summary>
                <small className="archive-note">
                  Archived research. Run a fresh cycle for current decisions.
                </small>
                <CycleReport run={r} accounts={accounts} accountId={scope} />
              </details>
            ))
          ) : (
            <p className="empty">Completed cycles will be saved here.</p>
          )}
        </>
      ) : (
        <>
          {records.isPending ? (
            <p className="empty" role="status">
              Loading records...
            </p>
          ) : visible?.length ? (
            visible.map((r) => (
              <details className="history-row" key={r.id}>
                <summary>
                  <span>
                    {r.kind === "BUY" || r.kind === "SELL"
                      ? `${r.kind === "BUY" ? "Bought" : "Sold"} ${Number(r.quantity).toLocaleString("en-CA", { maximumFractionDigits: 8 })}`
                      : r.kind ||
                        r.event ||
                        (tab === "orders"
                          ? "Broker order"
                          : tab === "archives"
                            ? "Source record"
                            : "Account snapshot")}
                    {r.symbol ? " / " + r.symbol : ""}
                    {r.reversed ? " / corrected entry" : ""}
                    <small>
                      {stamp(r.executed_at || r.as_of || r.created_at)}
                    </small>
                  </span>
                  <small>
                    {accounts.find((a) => a.account_id === r.account_id)
                      ?.account_name || "Workspace"}
                  </small>
                </summary>
                {tab === "transactions" &&
                ["BUY", "SELL"].includes(r.kind || "") ? (
                  <TradeRecord record={r} />
                ) : (
                  <>
                    <p>{r.amount ? money(r.amount, r.currency) : ""}</p>
                    <pre>{JSON.stringify(r, null, 2)}</pre>
                  </>
                )}
              </details>
            ))
          ) : (
            <p className="empty">No records yet.</p>
          )}
        </>
      )}
    </div>
  );
}
