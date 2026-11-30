"use client";
import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  formValues,
  localDate,
  requestId,
  money,
  unitPrice,
} from "@/lib/api";
import { calculateTrade } from "@/lib/trade-math";
import { Field, FormActions, type FormProps } from "@/components/form-fields";
import type { Account, Recommendation, BrokerOrder } from "@/types";
const activities = [
  ["BUY", "I bought shares or crypto"],
  ["SELL", "I sold shares or crypto"],
  ["DEPOSIT", "I added money"],
  ["WITHDRAWAL", "I took money out"],
  ["DIVIDEND", "I received a dividend"],
  ["FEE", "I paid an account charge"],
  ["TRANSFER_IN", "I moved shares or crypto into this account"],
  ["TRANSFER_OUT", "I moved shares or crypto out"],
  ["SPLIT", "There was a stock split"],
];
export function TransactionForm({
  accounts,
  account,
  rec,
  order,
  mutate,
  busy,
  done,
}: FormProps & {
  accounts: Account[];
  account?: Account;
  rec?: Recommendation;
  order?: BrokerOrder;
}) {
  const [accountId, setAccountId] = useState(
    account?.account_id || accounts[0]?.account_id || "",
  );
  const [kind, setKind] = useState(
    order?.side ||
      (rec ? (["BUY", "ADD"].includes(rec.action) ? "BUY" : "SELL") : "BUY"),
  );
  const [symbol, setSymbol] = useState(order?.symbol || rec?.symbol || "");
  const [quantity, setQuantity] = useState(
    String(
      order?.remaining_quantity ??
        rec?.remaining_quantity ??
        rec?.validation.quantity ??
        "",
    ),
  );
  const [price, setPrice] = useState("");
  const [extraCharge, setExtraCharge] = useState(false);
  const [charge, setCharge] = useState("0");
  const [fx, setFx] = useState("");
  const [checkedCharge, setCheckedCharge] = useState(false);
  const [key] = useState(requestId);
  const a = accounts.find((a) => a.account_id === accountId);
  const fill = ["BUY", "SELL"].includes(kind);
  const shares =
    fill || ["SPLIT", "TRANSFER_IN", "TRANSFER_OUT"].includes(kind);
  const needsSymbol = shares || kind === "DIVIDEND";
  const securities = useQuery({
    queryKey: ["trade-securities"],
    queryFn: () =>
      api<{ symbol: string; currency: string; asset_class: string }[]>(
        "securities",
      ),
    enabled: fill,
  });
  const exact = symbol.trim().toUpperCase();
  const sec = securities.data?.find((s) => s.symbol === exact);
  const quoteCurrency =
    rec?.validation.currency ||
    sec?.currency ||
    (exact
      ? /(?:\.(?:TO|V|NE)|-CAD)$/.test(exact)
        ? "CAD"
        : "USD"
      : a?.currency || "CAD");
  const foreign = fill && !!exact && quoteCurrency !== a?.currency;
  const coin =
    sec?.asset_class === "CRYPTO" ||
    a?.account_type === "CRYPTO" ||
    /-(CAD|USD)$/.test(exact);
  const unit = coin ? "coin" : "share";
  const units = coin ? "coins" : "shares";
  const currency = a?.currency || "CAD";
  const fee = extraCharge ? charge : "0";
  const summary = fill
    ? calculateTrade(
        kind as "BUY" | "SELL",
        quantity,
        price,
        fee,
        foreign ? fx : "1",
      )
    : null;
  function edited() {
    setCheckedCharge(false);
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    if (fill && (!summary || (summary.largeCharge && !checkedCharge))) return;
    if (
      await mutate(
        "transactions",
        {
          account_id: accountId,
          kind,
          symbol: needsSymbol ? exact : null,
          executed_at: new Date(v.executed_at).toISOString(),
          quantity: shares ? quantity : "0",
          price: fill || kind === "TRANSFER_IN" ? price || "0" : "0",
          amount: shares ? "0" : v.amount,
          fee: fill ? fee : "0",
          currency,
          fx_rate: fill && foreign ? fx : null,
          settlement_amount:
            fill && v.settlement_amount ? v.settlement_amount : null,
          reference: v.reference?.trim() || null,
          idempotency_key: key,
          note: v.note || "",
          recommendation_id: rec?.id || null,
          order_id: fill ? order?.id || null : null,
        },
        fill
          ? "Trade saved. Your cash and holdings are updated."
          : "Account activity saved.",
      )
    )
      done();
  }
  return (
    <form className="form transaction-form" onSubmit={submit}>
      <p className="muted">
        Use the completed trade receipt from your broker. We calculate the total
        for you.
      </p>
      <div className="form-grid">
        <Field label="Account">
          <select
            name="account_id"
            value={accountId}
            disabled={!!rec || !!order}
            onChange={(e) => {
              setAccountId(e.target.value);
              edited();
            }}
          >
            {accounts.map((a) => (
              <option key={a.account_id} value={a.account_id}>
                {a.account_name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="What did you do?">
          <select
            name="kind"
            value={kind}
            disabled={!!rec || !!order}
            onChange={(e) => {
              setKind(e.target.value);
              edited();
            }}
          >
            {activities.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {needsSymbol && (
        <Field
          label="Stock symbol or crypto pair"
          hint="For example: VFV.TO, MSFT or ETH-CAD."
        >
          <input
            name="symbol"
            value={symbol}
            readOnly={!!rec || !!order}
            onChange={(e) => {
              setSymbol(e.target.value);
              edited();
            }}
            required
          />
        </Field>
      )}
      <Field
        label={fill ? "When did you buy or sell?" : "When did this happen?"}
        hint="Use the date and time on your receipt, in your local time."
      >
        <input
          name="executed_at"
          type="datetime-local"
          step="1"
          defaultValue={localDate(true)}
          required
        />
      </Field>
      <div
        className={
          shares && (fill || kind === "TRANSFER_IN") ? "form-grid" : undefined
        }
      >
        {shares && (
          <Field
            label={
              kind === "SPLIT"
                ? "New shares for each old share"
                : fill
                  ? `Number of ${units} you ${kind === "BUY" ? "bought" : "sold"}`
                  : `Number of ${units} moved`
            }
            hint={
              kind === "SPLIT"
                ? "For a 2-for-1 split, enter 2."
                : `For 11 ${units}, enter 11.`
            }
          >
            <input
              name="quantity"
              type="number"
              min="0.00000001"
              step="0.00000001"
              value={quantity}
              onChange={(e) => {
                setQuantity(e.target.value);
                edited();
              }}
              required
            />
          </Field>
        )}
        {(fill || kind === "TRANSFER_IN") && (
          <Field
            label={
              fill
                ? `Price for one ${unit} (${quoteCurrency})`
                : `Average cost for one ${unit} (${currency})`
            }
            hint={
              fill
                ? `The price for ONE ${unit}, not the whole purchase. Example: 10 ${units} at $20 each means enter 20.`
                : "Leave blank if you do not know the original cost."
            }
          >
            <input
              name="price"
              type="number"
              min={fill ? "0.00000001" : "0"}
              step="0.00000001"
              value={price}
              onChange={(e) => {
                setPrice(e.target.value);
                edited();
              }}
              required={fill}
            />
          </Field>
        )}
      </div>
      {!shares && (
        <Field label={`Amount of money (${currency})`}>
          <input
            name="amount"
            type="number"
            min="0.00000001"
            step="0.00000001"
            required
          />
        </Field>
      )}
      {fill && (
        <>
          {foreign && (
            <Field
              label={`Exchange rate on your receipt (${currency} for 1 ${quoteCurrency})`}
              hint={`Example: if 100 ${quoteCurrency} cost 140 ${currency}, enter 1.4. Use the rate your broker actually charged.`}
            >
              <input
                name="fx_rate"
                type="number"
                min="0.00000001"
                step="0.00000001"
                value={fx}
                onChange={(e) => {
                  setFx(e.target.value);
                  edited();
                }}
                required
              />
            </Field>
          )}
          <div className="charge-section">
            <label className="checkbox">
              <input
                type="checkbox"
                checked={extraCharge}
                onChange={(e) => {
                  setExtraCharge(e.target.checked);
                  setCharge("0");
                  edited();
                }}
              />
              My broker charged an extra trading fee
            </label>
            <p className="field-hint">
              Only a separate commission or charge. Leave this off if there was
              no extra charge. Do not enter the purchase total here.
            </p>
            {extraCharge && (
              <Field
                label={`Extra trading charge (${currency})`}
                hint={
                  kind === "SELL"
                    ? "This is taken out of the money from your sale. Enter only the separate charge shown on your receipt."
                    : "This is added to the cost of the shares or coins. Enter only the extra amount shown on your receipt."
                }
              >
                <input
                  name="fee"
                  type="number"
                  min="0"
                  step="0.00000001"
                  value={charge}
                  onChange={(e) => {
                    setCharge(e.target.value);
                    edited();
                  }}
                  required
                />
              </Field>
            )}
          </div>
          {summary ? (
            <section className="trade-summary" aria-label="Trade total">
              <dl>
                <div>
                  <dt>
                    {quantity} {units} at {unitPrice(price, quoteCurrency)} each
                  </dt>
                  <dd>{money(summary.quoteSubtotal, quoteCurrency)}</dd>
                </div>
                {foreign && (
                  <div>
                    <dt>Converted to {currency}</dt>
                    <dd>{money(summary.accountSubtotal, currency)}</dd>
                  </div>
                )}
                <div>
                  <dt>Extra trading charge</dt>
                  <dd>{money(summary.charge, currency)}</dd>
                </div>
                <div className="trade-total">
                  <dt>
                    {summary.direction === "out"
                      ? `Money taken from ${a?.account_name || "your account"}`
                      : `Money added to ${a?.account_name || "your account"}`}
                  </dt>
                  <dd>{money(summary.total, currency)}</dd>
                </div>
              </dl>
              <p>
                Check that this total matches your broker&apos;s receipt before
                saving.
              </p>
            </section>
          ) : (
            <p className="field-hint" role="status">
              Enter the number of {units}, the price for one {unit}
              {foreign ? " and your exchange rate" : ""} to see the total.
            </p>
          )}
          {summary?.largeCharge && (
            <div className="charge-warning" role="alert">
              <p>
                This extra charge is as much as the {units} cost. If you entered
                the full purchase amount, turn off the extra charge above.
              </p>
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={checkedCharge}
                  onChange={(e) => setCheckedCharge(e.target.checked)}
                  required
                />
                I checked my receipt: this is a separate charge, not the
                purchase total.
              </label>
            </div>
          )}
        </>
      )}
      <details className="receipt-details">
        <summary>Receipt number or note (optional)</summary>
        <Field
          label="Trade confirmation number (optional)"
          hint="An order or transaction number from the receipt. Leave blank if you do not have one; do not enter the broker name."
        >
          <input name="reference" />
        </Field>
        {fill && (
          <Field
            label={`Total shown on your receipt (${currency}, optional)`}
            hint="Including any extra charge. We check this against the calculated total."
          >
            <input
              name="settlement_amount"
              type="number"
              min="0"
              step="0.00000001"
            />
          </Field>
        )}
        <Field label="Note (optional)">
          <textarea name="note" rows={2} />
        </Field>
      </details>
      <FormActions
        busy={busy}
        disabled={fill && (!summary || (summary.largeCharge && !checkedCharge))}
        label={
          fill
            ? kind === "BUY"
              ? "Save this purchase"
              : "Save this sale"
            : "Save account activity"
        }
      />
    </form>
  );
}
