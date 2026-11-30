"use client";
import type { ActivityRecord } from "@/types";
import { money, unitPrice } from "@/lib/api";
import { calculateTrade } from "@/lib/trade-math";
export function TradeRecord({ record: r }: { record: ActivityRecord }) {
  const currency = r.currency || "CAD";
  const quote = r.execution_currency || currency;
  const price = r.execution_price || r.price || "0";
  const quantity = r.quantity || "0";
  const fee = r.fee || "0";
  const summary = calculateTrade(
    r.kind === "SELL" ? "SELL" : "BUY",
    quantity,
    price,
    fee,
    quote === currency ? "1" : r.fx_rate || "",
  );
  const unit = /-(CAD|USD)$/.test(r.symbol || "") ? "coin" : "share";
  return (
    <div className="trade-record">
      {r.reversed && (
        <p className="correction-note">
          This entry was corrected. It does not affect your current balances.
        </p>
      )}
      <dl className="ticket">
        <div>
          <dt>{r.kind === "SELL" ? "Sold" : "Bought"}</dt>
          <dd>
            {Number(quantity).toLocaleString("en-CA", {
              maximumFractionDigits: 8,
            })}{" "}
            {unit}s of {r.symbol}
          </dd>
        </div>
        <div>
          <dt>
            Price for one {unit} ({quote})
          </dt>
          <dd>{unitPrice(price, quote)}</dd>
        </div>
        <div>
          <dt>Extra trading charge ({currency})</dt>
          <dd>{money(fee, currency)}</dd>
        </div>
        <div>
          <dt>
            {summary?.direction === "out"
              ? "Money taken from account"
              : "Money added to account"}{" "}
            ({currency})
          </dt>
          <dd>{money(r.settlement_amount ?? summary?.total, currency)}</dd>
        </div>
      </dl>
      {r.reference && (
        <p>
          <strong>Receipt / confirmation:</strong> {r.reference}
        </p>
      )}
      {r.correction_reason && (
        <p>
          <strong>Why it was corrected:</strong> {r.correction_reason}
        </p>
      )}
      {r.note && <p>{r.note}</p>}
      <details className="saved-record">
        <summary>Saved record details</summary>
        <pre>{JSON.stringify(r, null, 2)}</pre>
      </details>
    </div>
  );
}
