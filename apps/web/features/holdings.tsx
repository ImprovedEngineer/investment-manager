"use client";
import type { Holding } from "@/types";
import { money, unitPrice, stamp } from "@/lib/api";
export function Holdings({
  holdings,
  onSelect,
}: {
  holdings: Holding[];
  onSelect?: (h: Holding) => void;
}) {
  if (!holdings.length)
    return (
      <p className="empty">
        No holdings recorded yet. Add a dated account snapshot to get started.
      </p>
    );
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>Holding</th>
            <th>Quantity</th>
            <th>Reference price</th>
            <th>Value</th>
            <th>Gain / loss</th>
          </tr>
        </thead>
        <tbody>
          {holdings.map((h) => (
            <tr key={h.account_id + h.symbol}>
              <td>
                <button className="holding-link" onClick={() => onSelect?.(h)}>
                  <span
                    className={
                      "asset-icon " +
                      (h.asset_class === "CRYPTO" ? "crypto" : "")
                    }
                  >
                    {h.symbol.replace(/-.*/, "").slice(0, 2)}
                  </span>
                  <span>
                    <strong>{h.symbol}</strong>
                    <small>{h.account_name}</small>
                    {(h.management_state?.review_required || h.management_state?.requires_resolution) && <small>Management review required</small>}
                  </span>
                </button>
              </td>
              <td>
                {Number(h.quantity).toLocaleString("en-CA", {
                  maximumFractionDigits: 8,
                })}
              </td>
              <td>
                {unitPrice(h.price, h.currency)}
                <small>
                  {h.stale
                    ? "Needs refresh"
                    : h.currency +
                      " · " +
                      (h.price_as_of?.includes("T")
                        ? stamp(h.price_as_of)
                        : h.price_session || "Quote")}
                </small>
              </td>
              <td>
                {money(h.market_value, h.account_currency)}
                <small>{h.account_currency}</small>
              </td>
              <td
                className={Number(h.unrealized) >= 0 ? "positive" : "negative"}
              >
                {money(h.unrealized, h.account_currency)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
