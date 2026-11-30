"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, formValues, money, stamp } from "@/lib/api";
import type {
  Account,
  ActivityRecord,
  BrokerOrder,
  Orders,
  Portfolio,
  Recommendation,
} from "@/types";
import type { Task, WorkItem } from "@/lib/work-queue";
import { accountNeedsCheck } from "@/lib/work-queue";
import {
  AccountForm,
  CsvForm,
  EvidenceForm,
  OrderForm,
  SnapshotForm,
  VerificationForm,
} from "./forms";
import { Field } from "@/components/form-fields";
import { TransactionForm } from "./transaction-form";
import { ResearchDetails, Ticket } from "./actions";
import { ManagementForm } from "./management-form";
export type Mutation = (
  path: string,
  body: unknown,
  message?: string,
) => Promise<unknown>;
type Props = {
  task: Task;
  portfolio: Portfolio;
  recommendations: Recommendation[];
  orders: Orders;
  busy: boolean;
  mutate: Mutation;
  done: () => void;
  focus: (id: string) => void;
  runCycle: () => void;
};
export function WorkEditor(props: Props) {
  const {
    task,
    portfolio,
    orders,
    recommendations,
    busy,
    mutate,
    done,
    focus,
    runCycle,
  } = props;
  const [view, setView] = useState("root");
  const back = () => setView("root");
  const account = portfolio.accounts.find((a) => a.account_id === task.account?.account_id) || task.account;
  if (task.kind === "management")
    return <ManagementForm account={task.account} holding={task.holding} busy={busy} mutate={mutate} done={done} />;
  if (view !== "root" && account) {
    const rec = "rec" in task ? task.rec : undefined;
    const order = task.kind === "order" ? task.order : undefined;
    const intent = rec
      ? orders.intents.find((i) => i.recommendation_id === rec.id)
      : undefined;
    const linked = order
      ? orders.intents.find((i) => i.id === order.intent_id)
      : undefined;
    const linkedRec = linked
      ? recommendations.find(
          (r) => r.id === linked.recommendation_id && r.status === "APPROVED",
        )
      : undefined;
    const formDone =
      task.kind === "issue" || task.kind === "account" ? back : done;
    const issueSymbol =
      task.kind === "issue"
        ? task.issue.code.match(/Q-([A-Z]+)-/)?.[1]
        : undefined;
    return (
      <div className="inline-editor">
        <button className="text-button back-button" onClick={back}>
          Back to this step
        </button>
        {view === "snapshot" && (
          <SnapshotForm
            account={account}
            mutate={mutate}
            busy={busy}
            done={formDone}
          />
        )}
        {view === "verify" && (
          <VerificationForm
            account={account}
            mutate={mutate}
            busy={busy}
            done={formDone}
          />
        )}
        {view === "evidence" && rec && (
          <EvidenceForm rec={rec} mutate={mutate} busy={busy} done={back} />
        )}
        {view === "management" && issueSymbol && account.holdings.find((h) => h.symbol.split(".")[0] === issueSymbol) && <ManagementForm account={account} holding={account.holdings.find((h) => h.symbol.split(".")[0] === issueSymbol)!} busy={busy} mutate={mutate} done={back} />}
        {view === "fill" && (
          <TransactionForm
            accounts={portfolio.accounts}
            account={account}
            rec={linkedRec || rec}
            order={order}
            mutate={mutate}
            busy={busy}
            done={formDone}
          />
        )}
        {view === "order" && (
          <OrderForm
            account={account}
            rec={rec}
            intentId={intent?.id}
            symbol={issueSymbol ? issueSymbol + ".TO" : undefined}
            initialType={
              task.kind === "issue" && task.issue.code.includes("STOP")
                ? "STOP_MARKET"
                : "LIMIT"
            }
            mutate={mutate}
            busy={busy}
            done={formDone}
          />
        )}
      </div>
    );
  }
  if (task.kind === "add-account" || task.kind === "edit-account")
    return (
      <AccountForm
        account={task.account}
        mutate={mutate}
        busy={busy}
        done={done}
      />
    );
  if (task.kind === "snapshot" && account)
    return (
      <SnapshotForm account={account} mutate={mutate} busy={busy} done={done} />
    );
  if (task.kind === "transaction" && account)
    return (
      <TransactionForm
        accounts={portfolio.accounts}
        account={account}
        mutate={mutate}
        busy={busy}
        done={done}
      />
    );
  if (task.kind === "broker-order" && account)
    return (
      <OrderForm account={account} mutate={mutate} busy={busy} done={done} />
    );
  if (task.kind === "import" && account)
    return (
      <CsvForm account={account} mutate={mutate} busy={busy} done={done} />
    );
  if (task.kind === "correction" && account)
    return (
      <CorrectionForm
        account={account}
        busy={busy}
        mutate={mutate}
        done={done}
      />
    );
  if (task.kind === "override" && account && task.symbol)
    return account.holdings.find((h) => h.symbol === task.symbol)
      ? <ManagementForm account={account} holding={account.holdings.find((h) => h.symbol === task.symbol)!} busy={busy} mutate={mutate} done={done} />
      : <p role="alert">This holding changed. Refresh before recording a management decision.</p>;
  if (task.kind === "account") {
    const a = task.account;
    if (
      !a.confirmed_at ||
      a.cash === null
    )
      return (
        <SnapshotForm account={a} mutate={mutate} busy={busy} done={done} />
      );
    return (
      <div className="task-content">
        <p>
          Compare these recorded figures with <strong>{a.account_name}</strong>{" "}
          at your broker. Update anything that has changed.
        </p>
        <dl className="account-check">
          <div>
            <dt>Cash ({a.currency})</dt>
            <dd>{money(a.cash, a.currency)}</dd>
          </div>
          <div>
            <dt>Current reference value</dt>
            <dd>{money(a.market_value, a.currency)}</dd>
          </div>
        </dl>
        <div className="quantity-check">
          {a.holdings.length ? (
            a.holdings.map((h) => (
              <span key={h.symbol}>
                <strong>{h.symbol}</strong>{" "}
                {Number(h.quantity).toLocaleString("en-CA", {
                  maximumFractionDigits: 8,
                })}{" "}
                units
              </span>
            ))
          ) : (
            <span>No holdings recorded</span>
          )}
        </div>
        <small>Previously confirmed {stamp(a.confirmed_at)}</small>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (
              await mutate(
                "reconciliations",
                {
                  account_id: a.account_id,
                  as_of: new Date().toISOString(),
                  reported_cash: a.cash,
                  reported_equity: null,
                  positions_match: true,
                  orders_verified: true,
                  note: "Owner confirmed current cash, quantities and working orders against the broker. No new broker equity total asserted; value uses current market references.",
                },
                "Account confirmed. Related action checks updated.",
              )
            )
              done();
          }}
        >
          <label className="checkbox">
            <input type="checkbox" required />I checked my broker: cash and
            quantities match, and all working orders are recorded here (or there are none).
          </label>
          <div className="task-actions">
            <button disabled={busy}>Confirm these figures</button>
            <button
              className="secondary"
              type="button"
              onClick={() => setView("verify")}
            >
              Edit cash / equity
            </button>
            <button
              className="text-button"
              type="button"
              onClick={() => setView("snapshot")}
            >
              Update holdings
            </button>
          </div>
        </form>
        <button className="text-button" onClick={() => setView("order")}>
          Record an existing broker order
        </button>
      </div>
    );
  }
  if (task.kind === "issue")
    return (
      <IssueEditor
        task={task}
        busy={busy}
        mutate={mutate}
        done={done}
        onOrder={() => setView("order")}
        onFill={() => setView("fill")}
        onManagement={task.account?.holdings.some((h) => h.symbol.split(".")[0] === task.issue.code.match(/Q-([A-Z]+)-/)?.[1]) ? () => setView("management") : undefined}
      />
    );
  if (task.kind === "order")
    return (
      <OrderEditor
        order={task.order}
        busy={busy}
        mutate={mutate}
        done={done}
        onFill={() => setView("fill")}
      />
    );
  if (task.kind === "decision") {
    const r = task.rec;
    const related = portfolio.issues.find(
      (i) => !i.account_id || i.account_id === r.account_id,
    );
    const needsAccount = accountNeedsCheck(task.account);
    const evidence = r.validation.blockers.some((b) =>
      /independent|spread|issuer|event|news/i.test(b),
    );
    return (
      <div className="task-content">
        <p>{r.proposal.thesis}</p>
        <Ticket rec={r} />
        {r.validation.blockers.length > 0 && (
          <div className="checks">
            <strong>Before you can approve</strong>
            <ul>
              {r.validation.blockers.map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>
            <div className="task-actions">
              {needsAccount && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => focus("account:" + r.account_id)}
                >
                  Confirm account first
                </button>
              )}
              {related && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => focus("issue:" + related.id)}
                >
                  Resolve the account question
                </button>
              )}
              {evidence && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => setView("evidence")}
                >
                  Add price / news check
                </button>
              )}
            </div>
            <small>
              Saving facts updates these checks automatically. New market
              research still requires a cycle.
            </small>
          </div>
        )}
        <div className="task-actions">
          <button
            disabled={busy || !r.validation.eligible}
            onClick={async () => {
              if (
                await mutate(
                  `recommendations/${r.id}/decision`,
                  {
                    decision: "APPROVED",
                    reason:
                      "Reviewed and approved by the account owner from Overview.",
                  },
                  "Action approved. Record what happens at the broker next.",
                )
              )
                done();
            }}
          >
            Approve action
          </button>
          <button
            className="secondary"
            disabled={busy}
            onClick={async () => {
              if (
                await mutate(
                  `recommendations/${r.id}/decision`,
                  {
                    decision: "REJECTED",
                    reason: "Declined by the account owner from Overview.",
                  },
                  "Action declined.",
                )
              )
                done();
            }}
          >
            Decline
          </button>
          {!r.validation.eligible && (
            <button className="text-button" disabled={busy} onClick={runCycle}>
              Run a fresh cycle
            </button>
          )}
        </div>
        <small>
          Approval records your decision. Saving a completed trade updates your
          cash and holdings.
        </small>
        <ResearchDetails proposal={r.proposal} />
      </div>
    );
  }
  if (task.kind === "execution")
    return (
      <div className="task-content">
        <p>
          You approved this plan. After buying or selling at your broker, save
          the completed trade here.
        </p>
        <Ticket rec={task.rec} />
        <div className="task-actions">
          <button disabled={busy} onClick={() => setView("fill")}>
            Record completed trade
          </button>
          <button
            className="secondary"
            disabled={busy}
            onClick={() => setView("order")}
          >
            I placed an order
          </button>
          <button
            className="text-button"
            disabled={busy}
            onClick={async () => {
              if (
                await mutate(
                  `recommendations/${task.rec.id}/decision`,
                  {
                    decision: "REJECTED",
                    reason:
                      "Owner will not place the unexecuted remainder; any recorded fills are retained.",
                  },
                  "Unexecuted plan closed. Recorded fills retained.",
                )
              )
                done();
            }}
          >
            Won't place the remainder
          </button>
        </div>
        <ResearchDetails proposal={task.rec.proposal} />
      </div>
    );
  return null;
}

function IssueEditor({
  task,
  busy,
  mutate,
  done,
  onOrder,
  onFill,
  onManagement,
}: {
  task: Extract<WorkItem, { kind: "issue" }>;
  busy: boolean;
  mutate: Mutation;
  done: () => void;
  onOrder: () => void;
  onFill: () => void;
  onManagement?: () => void;
}) {
  const override = task.issue.code.includes("OVERRIDE");
  return (
    <div className="task-content">
      <p>{task.issue.description}</p>
      {task.account && (
        <div className="task-actions utility-actions">
          {onManagement && <button className="secondary" disabled={busy} onClick={onManagement}>Review dated management terms</button>}
          <button className="secondary" disabled={busy} onClick={onOrder}>
            Record a broker order
          </button>
          <button className="secondary" disabled={busy} onClick={onFill}>
            Record a completed trade
          </button>
        </div>
      )}
      <form
        className="compact-form"
        onSubmit={async (e) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          if (
            await mutate(
              `issues/${task.issue.id}/resolve`,
              { reason: v.reason },
              "Account question resolved. Related checks updated.",
            )
          )
            done();
        }}
      >
        {override && <p>Record prospective decisions using the dated management review. Resolving this question preserves the original entry record.</p>}
        <Field label="What did you confirm or resolve?">
          <textarea
            name="reason"
            required
            minLength={override ? 10 : 5}
            rows={3}
            placeholder="Record the actual outcome and where you checked it."
          />
        </Field>
        <button disabled={busy}>Save resolution</button>
      </form>
      <small>Saving this note does not place an order or create a fill.</small>
    </div>
  );
}
function OrderEditor({
  order: o,
  busy,
  mutate,
  done,
  onFill,
}: {
  order: BrokerOrder;
  busy: boolean;
  mutate: Mutation;
  done: () => void;
  onFill: () => void;
}) {
  const [status, setStatus] = useState("");
  return (
    <div className="task-content">
      <p>
        {o.side} {o.quantity} {o.symbol} / {o.order_type.replaceAll("_", " ")}.{" "}
        <strong>{o.remaining_quantity} units remain.</strong>
      </p>
      <small>
        Broker reference {o.broker_reference}. Recorded {stamp(o.placed_at)}.
      </small>
      <div className="task-actions">
        <button disabled={busy} onClick={onFill}>
          Record a completed trade
        </button>
        <button
          className="secondary"
          disabled={busy}
          onClick={async () => {
            if (
              await mutate(
                `orders/${o.id}/review`,
                {
                  reason:
                    "Owner checked the broker and confirmed the remaining order is still working.",
                },
                "Order confirmed. It remains visible under waiting orders.",
              )
            )
              done();
          }}
        >
          Still working at broker
        </button>
        <button
          className="text-button"
          disabled={busy}
          onClick={() => setStatus("CANCELLED")}
        >
          It was cancelled
        </button>
        <button
          className="text-button"
          disabled={busy}
          onClick={() => setStatus("EXPIRED")}
        >
          It expired
        </button>
      </div>
      {status && (
        <form
          className="compact-form"
          onSubmit={async (e) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            if (
              await mutate(
                `orders/${o.id}/status`,
                { status, reason: v.reason },
                "Broker order status recorded.",
              )
            )
              done();
          }}
        >
          <Field label="Broker confirmation / notes">
            <input
              name="reason"
              minLength={5}
              required
              placeholder="How and when you confirmed the status"
            />
          </Field>
          <button disabled={busy}>Record {status.toLowerCase()}</button>
        </form>
      )}
    </div>
  );
}
function CorrectionForm({
  account,
  busy,
  mutate,
  done,
}: {
  account: Account;
  busy: boolean;
  mutate: Mutation;
  done: () => void;
}) {
  const tx = useQuery({
    queryKey: ["corrections", account.account_id],
    queryFn: () =>
      api<ActivityRecord[]>("transactions?account_id=" + account.account_id),
  });
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = formValues(e.currentTarget);
        if (
          await mutate(
            `transactions/${v.identifier}/reverse`,
            { reason: v.reason },
            "Correction recorded. Original entry retained.",
          )
        )
          done();
      }}
    >
      <p>
        Select an incorrect confirmed entry. Record its replacement separately
        after reversing it.
      </p>
      <Field label="Entry to correct">
        <select name="identifier" required defaultValue="">
          <option value="" disabled>
            Select a transaction
          </option>
          {tx.data
            ?.filter((t) => !t.reversed)
            .map((t) => (
              <option key={t.id} value={t.id}>
                {t.kind} {t.symbol || ""} /{" "}
                {t.quantity && Number(t.quantity) > 0
                  ? t.quantity + " units"
                  : money(t.amount, account.currency)}{" "}
                / {stamp(t.executed_at)}
              </option>
            ))}
        </select>
      </Field>
      {tx.error && <p role="alert">{tx.error.message}</p>}
      <Field label="Correction reason">
        <textarea name="reason" minLength={5} required rows={3} />
      </Field>
      <button disabled={busy}>Reverse incorrect entry</button>
    </form>
  );
}
