"use client";
import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { api, formValues, localDate, money } from "@/lib/api";
import type { Account, Recommendation, Settings } from "@/types";
import {
  Field,
  FormActions as Actions,
  type FormProps as Props,
} from "@/components/form-fields";
import { SourceHealthPanel } from "./source-health";
import type { SourceHealth } from "@/types";
const optional = (v: string) => v.trim() || null;
const iso = (v: string) => new Date(v).toISOString();

export function AccountForm({
  mutate,
  busy,
  done,
  account,
}: Props & { account?: Account }) {
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = formValues(e.currentTarget);
        if (
          await mutate(
            account ? "accounts/" + account.account_id : "accounts",
            {
              ...v,
              currency: v.currency || account?.currency,
              fractional_shares: v.fractional_shares === "on",
              execution_fee_rate: String(Number(v.execution_fee_rate) / 100),
            },
            account
              ? "Account details saved."
              : "Account added. Add its current balances when ready.",
          )
        )
          done();
      }}
    >
      <p className="muted">
        Add the account first, then enter its current holdings and cash.
      </p>
      <Field label="Account name">
        <input
          name="name"
          placeholder="e.g. Crypto account"
          required
          minLength={2}
          defaultValue={account?.account_name || ""}
        />
      </Field>
      <div className="form-grid">
        <Field label="Account type">
          <select
            name="account_type"
            defaultValue={account?.account_type || "INVESTMENT"}
          >
            <option value="INVESTMENT">Investment</option>
            <option>TFSA</option>
            <option>CRYPTO</option>
            <option>RRSP</option>
            <option>OTHER</option>
          </select>
        </Field>
        <Field label="Cash currency">
          <select
            name="currency"
            defaultValue={account?.currency || "CAD"}
            disabled={!!account?.confirmed_at}
          >
            <option>CAD</option>
            <option>USD</option>
          </select>
        </Field>
      </div>
      <Field label="Broker or platform">
        <input
          name="broker"
          placeholder="Any broker or exchange"
          defaultValue={account?.broker || ""}
        />
      </Field>
      <Field label="Strategy profile">
        <select
          name="strategy_profile"
          defaultValue={account?.strategy_profile || "CORE_ACTIVE"}
        >
          <option value="CORE_ACTIVE">Core + active · 80/20 reference</option>
          <option value="TACTICAL">Active · selective risk limits</option>
          <option value="CRYPTO">Crypto · smaller risk per entry</option>
        </select>
      </Field>
      <Field label="Estimated one-way fees / spread (%)">
        <input
          type="number"
          name="execution_fee_rate"
          min="0"
          max="5"
          step="0.001"
          defaultValue={
            account?.execution_fee_rate !== undefined
              ? String(Number(account.execution_fee_rate) * 100)
              : "0.3"
          }
          required
        />
      </Field>
      <label className="checkbox">
        <input
          name="fractional_shares"
          type="checkbox"
          defaultChecked={account?.fractional_shares}
        />
        Broker supports fractional shares (crypto always uses fractions)
      </label>
      <Actions
        busy={busy}
        label={account ? "Save account details" : "Add account"}
      />
    </form>
  );
}

export function SnapshotForm({
  account: a,
  mutate,
  busy,
  done,
}: Props & { account: Account }) {
  const [positions, setPositions] = useState(
    a.holdings.map((h) => ({
      symbol: h.symbol,
      quantity: h.quantity,
      average_cost: h.average_cost === null ? "" : String(h.average_cost),
    })),
  );
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    if (
      await mutate(
        "statements",
        {
          account_id: a.account_id,
          as_of: iso(v.as_of),
          cash: optional(v.cash),
          reported_equity: optional(v.reported_equity),
          positions: positions.map((p) => ({
            ...p,
            average_cost: optional(p.average_cost),
          })),
          source: v.source,
          orders_verified: v.orders_verified === "on",
          acknowledge_history_gap: v.acknowledge_history_gap === "on",
          history_complete: false,
        },
        "Dated account snapshot saved. Previous records retained.",
      )
    )
      done();
  }
  return (
    <form className="form" onSubmit={submit}>
      <p>
        Enter the current state of <strong>{a.account_name}</strong>. This is a
        dated snapshot; it does not create trades.
      </p>
      <div className="form-grid">
        <Field label="Snapshot date & time (your local time)">
          <input
            name="as_of"
            type="datetime-local"
            step="1"
            defaultValue={localDate(true)}
            required
          />
        </Field>
        <Field label={`Cash balance (${a.currency})`}>
          <input
            name="cash"
            type="number"
            min="0"
            step="0.01"
            defaultValue={a.cash === null ? "" : String(a.cash)}
            placeholder="Leave blank if unknown"
          />
        </Field>
        <Field label={`Broker-reported total equity (${a.currency})`}>
          <input
            name="reported_equity"
            type="number"
            min="0"
            step="0.01"
            placeholder="Enter a current broker total, or leave blank"
          />
        </Field>
      </div>
      <h3>Holdings</h3>
      <p className="muted">
        Average cost is per unit in {a.currency}, including historical execution
        FX. Leave it blank if unknown.
      </p>
      <div className="position-rows">
        {positions.map((p, i) => (
          <div className="position-row" key={i}>
            <input
              aria-label={`Symbol ${i + 1}`}
              placeholder="Ticker e.g. BTC-CAD"
              value={p.symbol}
              required
              onChange={(e) =>
                setPositions(
                  positions.map((r, n) =>
                    n === i ? { ...r, symbol: e.target.value } : r,
                  ),
                )
              }
            />
            <input
              aria-label={`Quantity ${i + 1}`}
              placeholder="Quantity"
              type="number"
              min="0.00000001"
              step="0.00000001"
              value={p.quantity}
              required
              onChange={(e) =>
                setPositions(
                  positions.map((r, n) =>
                    n === i ? { ...r, quantity: e.target.value } : r,
                  ),
                )
              }
            />
            <input
              aria-label={`Average cost ${i + 1}`}
              placeholder="Avg cost (optional)"
              type="number"
              min="0"
              step="0.00000001"
              value={p.average_cost}
              onChange={(e) =>
                setPositions(
                  positions.map((r, n) =>
                    n === i ? { ...r, average_cost: e.target.value } : r,
                  ),
                )
              }
            />
            <button
              className="icon"
              type="button"
              aria-label={`Remove holding ${i + 1}`}
              onClick={() => setPositions(positions.filter((_, n) => n !== i))}
            >
              <X size={16} />
            </button>
          </div>
        ))}
      </div>
      <button
        className="secondary"
        type="button"
        onClick={() =>
          setPositions([
            ...positions,
            { symbol: "", quantity: "", average_cost: "" },
          ])
        }
      >
        <Plus size={15} /> Add holding
      </button>
      <Field label="Source / notes">
        <input
          name="source"
          defaultValue="Current account statement supplied by account owner"
          minLength={5}
          required
        />
      </Field>
      <label className="checkbox">
        <input name="orders_verified" type="checkbox" />I checked working orders
        at the broker; they are recorded here or there are none.
      </label>
      <label className="checkbox">
        <input
          name="acknowledge_history_gap"
          type="checkbox"
          required={!!a.confirmed_at}
        />
        I understand that this preserves a new snapshot, with a gap wherever
        past trades are unknown.
      </label>
      <Actions busy={busy} label="Save account snapshot" />
    </form>
  );
}

export function VerificationForm({
  account: a,
  mutate,
  busy,
  done,
}: Props & { account: Account }) {
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = formValues(e.currentTarget);
        if (
          await mutate(
            "reconciliations",
            {
              account_id: a.account_id,
              as_of: iso(v.as_of),
              reported_cash: v.reported_cash,
              reported_equity: optional(v.reported_equity),
              positions_match: v.positions_match === "on",
              orders_verified: v.orders_verified === "on",
              note: v.note,
            },
            "Account confirmed. Related action checks updated.",
          )
        )
          done();
      }}
    >
      <p>
        Compare <strong>{a.account_name}</strong> with your broker now. If
        quantities or cash differ, use Update balances or record missing
        confirmed transactions first.
      </p>
      <Field label="As of (your local time)">
        <input
          name="as_of"
          type="datetime-local"
          step="1"
          defaultValue={localDate(true)}
          required
        />
      </Field>
      <div className="form-grid">
        <Field label={`Reported cash (${a.currency})`}>
          <input
            name="reported_cash"
            type="number"
            min="0"
            step="0.01"
            defaultValue={a.cash === null ? "" : String(a.cash)}
            required
          />
        </Field>
        <Field label={`Current broker equity (${a.currency}, optional)`}>
          <input
            name="reported_equity"
            type="number"
            min="0.01"
            step="0.01"
            placeholder="Leave blank to use current market values"
          />
        </Field>
      </div>
      <label className="checkbox">
        <input name="positions_match" type="checkbox" required />
        All recorded quantities match my broker.
      </label>
      <label className="checkbox">
        <input name="orders_verified" type="checkbox" required />
        All working orders, including stops, are accurately recorded (or there
        are none).
      </label>
      <Field label="Verification notes">
        <input
          name="note"
          minLength={5}
          required
          placeholder="Confirmed against account screen"
        />
      </Field>
      <Actions busy={busy} label="Confirm account" />
    </form>
  );
}

export function EvidenceForm({
  rec: r,
  mutate,
  busy,
  done,
}: Props & { rec: Recommendation }) {
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = formValues(e.currentTarget);
        if (
          await mutate(
            "evidence-checks",
            {
              symbol: r.symbol,
              session: v.session,
              independent_close: v.independent_close,
              source_url: v.source_url,
              news_reviewed: v.news_reviewed === "on",
              next_event: optional(v.next_event),
              spread_pct: v.spread_pct,
              note: v.note,
            },
            "Evidence saved. Related action checks updated.",
          )
        )
          done();
      }}
    >
      <p>
        Verify {r.symbol} against a source independent of Yahoo. Research does
        not substitute for checking the current spread and account state.
      </p>
      <Field label="Completed price session">
        <input name="session" type="date" required />
      </Field>
      <Field label="Independent session close (quote currency)">
        <input
          name="independent_close"
          type="number"
          min="0.00000001"
          step="0.00000001"
          required
        />
      </Field>
      <Field label="Independent price source URL">
        <input name="source_url" type="url" required placeholder="https://…" />
      </Field>
      <Field label="Observed live bid–ask spread (%)">
        <input
          name="spread_pct"
          type="number"
          min="0"
          max="100"
          step="0.001"
          required
        />
      </Field>
      <Field label="Next issuer-confirmed earnings / event date (stocks)">
        <input name="next_event" type="date" />
      </Field>
      <label className="checkbox">
        <input name="news_reviewed" type="checkbox" required />I reviewed
        primary issuer/project news and material adverse developments.
      </label>
      <Field label="Sources and verification notes">
        <textarea name="note" minLength={10} rows={3} required />
      </Field>
      <Actions busy={busy} label="Save evidence check" />
    </form>
  );
}

export function SettingsForm({ mutate, busy, done }: Props) {
  const [monthlyBudget, setMonthlyBudget] = useState<string | null>(null);
  const query = useQuery({
    queryKey: ["settings"],
    queryFn: () =>
      api<{
        settings: Settings;
        openai_configured: boolean;
        strategy_id: string;
        versions: { id: string; source_text: string }[];
        settings_source: string;
        budget_defaults_differ: boolean;
        environment_budget_defaults: { monthly_budget: string; per_job_budget: string };
      }>("settings"),
  });
  const system = useQuery({
    queryKey: ["system"],
    queryFn: () =>
      api<{
        usage: {
          spent: string;
          reserved: string;
          daily_limit: string;
          daily_spent: string;
          daily_reserved: string;
          daily_remaining: string;
          days_in_month: number;
          weekdays_in_month: number;
          budget_days: string;
        };
        budget: string;
        source_health: SourceHealth;
      }>("system"),
  });
  if (!query.data) return <p>{query.error?.message || "Loading settings…"}</p>;
  const s = query.data.settings;
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = formValues(e.currentTarget);
        const dailyEnabled = e.currentTarget.elements.namedItem(
          "daily_enabled",
        ) as HTMLInputElement | null;
        const automaticAi = e.currentTarget.elements.namedItem(
          "automatic_ai",
        ) as HTMLInputElement | null;
        const [postMarketHour, postMarketMinute] = (
          v.post_market_time || `${s.post_market_hour}:${s.post_market_minute}`
        )
          .split(":")
          .map(Number);
        if (
          await mutate(
            "settings",
            {
              ...s,
              reasoning_effort: v.reasoning_effort,
              monthly_budget: v.monthly_budget,
              per_job_budget: v.per_job_budget,
              web_search_calls: Number(v.web_search_calls ?? s.web_search_calls),
              enforce_daily_budget: v.enforce_daily_budget === "on",
              daily_enabled: dailyEnabled?.checked ?? s.daily_enabled,
              automatic_ai: automaticAi?.checked ?? s.automatic_ai,
              post_market_hour: postMarketHour,
              post_market_minute: postMarketMinute,
              universe: v.universe.split(/[\s,]+/).filter(Boolean),
              core_symbols: v.core_symbols.split(/[\s,]+/).filter(Boolean),
              reason: v.reason,
            },
            "Settings saved. Operating changes preserve existing trade approvals.",
          )
        )
          done();
      }}
    >
      <div className="settings-model">
        <span className="eyebrow">ALL AI RESEARCH & DECISIONS</span>
        <h3>GPT-6.1 Sol</h3>
        <p>
          {query.data.openai_configured
            ? "API key configured"
            : "Add OPENAI_API_KEY to .env and restart API/worker."}
        </p>
      </div>
      <Field label="Reasoning effort">
        <select name="reasoning_effort" defaultValue={s.reasoning_effort}>
          <option value="high">High</option>
          <option value="xhigh">Extra high</option>
          <option value="max">Maximum</option>
        </select>
      </Field>
      <Field
        label="Maximum web research calls per cycle"
        hint="Research uses up to this many searches and page checks within your budget."
      >
        <input
          name="web_search_calls"
          type="number"
          min="3"
          max="20"
          step="1"
          defaultValue={s.web_search_calls}
          required
        />
      </Field>
      <div className="form-grid">
        <Field label="Monthly research budget (USD)">
          <input
            name="monthly_budget"
            type="number"
            min="0"
            max="5000"
            step="0.01"
            value={monthlyBudget ?? s.monthly_budget}
            onChange={(e) => setMonthlyBudget(e.target.value)}
            required
          />
        </Field>
        <Field label="Maximum per run (USD)">
          <input
            name="per_job_budget"
            type="number"
            min="0"
            max="25"
            step="0.01"
            defaultValue={s.per_job_budget}
            required
          />
        </Field>
      </div>
      {system.data && (
        <div className="budget-summary">
          <p>
            Weekday allowance:{" "}
            <strong>
              {money(
                Number(monthlyBudget ?? s.monthly_budget) /
                  system.data.usage.weekdays_in_month,
                "USD",
              )}
            </strong>{" "}
            suggested across {system.data.usage.weekdays_in_month} weekdays (Monday–Friday).
            Paid research pauses on weekends. The monthly budget and per-run
            ceiling always apply.
          </p>
          <small>
            Today: {money(system.data.usage.daily_spent, "USD")} used /{" "}
            {money(system.data.usage.daily_reserved, "USD")} reserved.
            {" "}{money(system.data.usage.daily_remaining, "USD")} available
            {s.enforce_daily_budget === false ? " within the monthly ceiling" : " within today's allowance"}.
          </small>
          <br />
          <small>
            This month: {money(system.data.usage.spent, "USD")} estimated usage
            · {money(system.data.usage.reserved, "USD")} reserved for active or unresolved requests.
            Conservative estimates; provider billing is
            authoritative.
          </small>
          <p className="muted">
            Daily pacing can be advisory during testing. These are application estimates; provider billing is
            authoritative.
          </p>
        </div>
      )}
      <label className="checkbox">
        <input name="enforce_daily_budget" type="checkbox" defaultChecked={s.enforce_daily_budget !== false} />
        Enforce the suggested daily allowance as a hard limit
      </label>
      <small>Leave off to share this month's budget across weekday test runs. Saved Settings control the running budget; .env values are startup defaults for a new installation.</small>
      {query.data.budget_defaults_differ && (
        <p className="muted">
          Container startup defaults differ: {money(query.data.environment_budget_defaults.monthly_budget, "USD")}
          {" "}monthly / {money(query.data.environment_budget_defaults.per_job_budget, "USD")} per run.
          The saved limits shown above control research.
        </p>
      )}
      {system.data && <SourceHealthPanel health={system.data.source_health} />}
      <div className="field" role="group" aria-label="Weekday schedule">
        <strong>Weekday schedule</strong>
        <label className="checkbox">
          <input
            name="daily_enabled"
            type="checkbox"
            defaultChecked={s.daily_enabled}
          />
          Run a cycle every weekday
        </label>
        <label className="checkbox">
          <input
            name="automatic_ai"
            type="checkbox"
            defaultChecked={s.automatic_ai}
          />
          Include AI research in scheduled cycles
        </label>
        <Field label="Weekday cycle time (Eastern)">
          <input
            name="post_market_time"
            type="time"
            min="16:00"
            max="23:59"
            step="60"
            defaultValue={`${String(s.post_market_hour).padStart(2, "0")}:${String(s.post_market_minute).padStart(2, "0")}`}
            required
          />
        </Field>
        <p className="muted">
          Monday–Friday, including exchange holidays. Closed exchanges use their
          last completed session. Keep this computer and Docker running.
          Trades require your manual review and execution.
        </p>
      </div>
      <details>
        <summary>Research universe & strategy</summary>
        <Field label="Screened symbols (comma or space separated)">
          <textarea
            rows={5}
            name="universe"
            defaultValue={s.universe.join(", ")}
          />
        </Field>
        <Field label="Approved core ETFs (verified ETFs only)">
          <textarea
            rows={2}
            name="core_symbols"
            defaultValue={s.core_symbols.join(", ")}
          />
        </Field>
        <details>
          <summary>Read current strategy rules</summary>
          <pre>{query.data.versions[0]?.source_text}</pre>
        </details>
      </details>
      <Field label="Reason for this strategy/settings change">
        <input
          name="reason"
          minLength={5}
          required
          defaultValue="Portfolio advisor settings reviewed"
        />
      </Field>
      <Actions busy={busy} label="Save settings" />
    </form>
  );
}

export function CsvForm({
  account: a,
  mutate,
  busy,
  done,
}: Props & { account: Account }) {
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<{
    id: string;
    report: {
      rows: { row: number; status: string; error?: string; data?: unknown }[];
      timezone: string;
    };
  } | null>(null);
  return (
    <div className="form">
      <p>
        Import confirmed activity into {a.account_name}. Exact headers: kind,
        symbol, executed_at, quantity, price, fee, amount, currency, reference.
        Optional: fx_rate, settlement_amount. BUY/SELL use amount 0. Use
        explicit CAD/USD cash currency, exact Yahoo symbols and positive cash
        amounts.
      </p>
      <input
        aria-label="CSV file"
        type="file"
        accept=".csv,text/csv"
        onChange={async (e) => {
          const f = e.target.files?.[0];
          if (f) {
            setText(await f.text());
            setPreview(null);
          }
        }}
      />
      <textarea
        aria-label="CSV contents"
        rows={8}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setPreview(null);
        }}
      />
      <button
        className="secondary"
        disabled={busy || !text}
        onClick={async () => {
          const result = await mutate(
            "imports/preview",
            { text, account_id: a.account_id, mapping: {} },
            "Preview ready; review every row before applying.",
          );
          if (result) setPreview(result as typeof preview);
        }}
      >
        Preview CSV
      </button>
      {preview && (
        <>
          <p>{preview.report.timezone}</p>
          <div className="csv-rows">
            {preview.report.rows.map((r) => (
              <details key={r.row}>
                <summary>
                  Row {r.row} · {r.status}
                </summary>
                <pre>{r.error || JSON.stringify(r.data, null, 2)}</pre>
              </details>
            ))}
          </div>
          <button
            disabled={
              busy || preview.report.rows.some((r) => r.status === "INVALID")
            }
            onClick={async () => {
              if (
                await mutate(
                  `imports/${preview.id}/apply`,
                  {},
                  "Confirmed transactions imported.",
                )
              )
                done();
            }}
          >
            Apply reviewed import
          </button>
        </>
      )}
    </div>
  );
}

export function OrderForm({
  account: a,
  mutate,
  busy,
  done,
  rec,
  intentId,
  symbol,
  initialType = "LIMIT",
}: Props & {
  account: Account;
  rec?: Recommendation;
  intentId?: string;
  symbol?: string;
  initialType?: string;
}) {
  const [kind, setKind] = useState(initialType);
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = formValues(e.currentTarget);
        if (
          await mutate(
            "orders",
            {
              account_id: a.account_id,
              symbol: rec?.symbol || v.symbol,
              side: rec
                ? ["BUY", "ADD"].includes(rec.action)
                  ? "BUY"
                  : "SELL"
                : v.side,
              intent_id: intentId || null,
              order_type: kind,
              quantity: v.quantity,
              limit_price: kind === "LIMIT" ? v.limit_price : null,
              stop_price: kind === "STOP_MARKET" ? v.stop_price : null,
              broker_reference: v.broker_reference,
              placed_at: iso(v.placed_at),
              expires_at: v.expires_at ? iso(v.expires_at) : null,
            },
            "Working broker order recorded. No fill was created.",
          )
        )
          done();
      }}
    >
      <p>
        Record an order already placed at your broker, including protective
        stops. This reserves shares or cash without recording a fill.
      </p>
      <Field label="Exact symbol">
        <input
          name="symbol"
          required
          defaultValue={rec?.symbol || symbol || ""}
          readOnly={!!rec}
        />
      </Field>
      <div className="form-grid">
        <Field label="Side">
          <select
            name="side"
            defaultValue={
              rec
                ? ["BUY", "ADD"].includes(rec.action)
                  ? "BUY"
                  : "SELL"
                : "SELL"
            }
            disabled={!!rec}
          >
            <option>SELL</option>
            <option>BUY</option>
          </select>
        </Field>
        <Field label="Order type">
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option>LIMIT</option>
            <option>MARKET</option>
            <option>STOP_MARKET</option>
          </select>
        </Field>
      </div>
      <Field label="Order quantity">
        <input
          name="quantity"
          type="number"
          min="0.00000001"
          step="0.00000001"
          required
          defaultValue={
            rec
              ? String(rec.remaining_quantity ?? rec.validation.quantity ?? "")
              : ""
          }
        />
      </Field>
      {kind === "LIMIT" && (
        <Field label="Limit price (quote currency)">
          <input
            name="limit_price"
            type="number"
            min="0.00000001"
            step="0.00000001"
            required
          />
        </Field>
      )}
      {kind === "STOP_MARKET" && (
        <Field label="Stop price (quote currency)">
          <input
            name="stop_price"
            type="number"
            min="0.00000001"
            step="0.00000001"
            required
          />
        </Field>
      )}
      <Field label="Broker order reference">
        <input name="broker_reference" required />
      </Field>
      <Field label="Placed at (your local time)">
        <input
          type="datetime-local"
          step="1"
          name="placed_at"
          defaultValue={localDate(true)}
          required
        />
      </Field>
      <Field label="Expires at (optional)">
        <input type="datetime-local" step="1" name="expires_at" />
      </Field>
      <Actions busy={busy} label="Record broker order" />
    </form>
  );
}
