"use client";
import { useState } from "react";
import { Plus } from "lucide-react";
import { api, unitPrice } from "@/lib/api";
import type { Watch } from "@/types";
import { Empty } from "@/components/primitives";
type Mutation = (
  path: string,
  body: unknown,
  message?: string,
) => Promise<unknown>;
export function Watchlist({
  rows,
  busy,
  mutate,
}: {
  rows: Watch[];
  busy: boolean;
  mutate: Mutation;
}) {
  const [symbol, setSymbol] = useState("");
  const [results, setResults] = useState<{ symbol: string; name: string }[]>(
    [],
  );
  const [error, setError] = useState("");
  return (
    <section className="panel">
      <form
        className="watch-add"
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await mutate(
              "watchlist",
              { symbol, watch: true },
              "Added to watchlist. It will be checked on the next run.",
            )
          ) {
            setSymbol("");
            setResults([]);
          }
        }}
      >
        <label>
          Follow a symbol
          <input
            aria-label="Watchlist symbol"
            placeholder="e.g. MSFT, VFV.TO, BTC-CAD"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            required
          />
        </label>
        <button
          className="secondary"
          type="button"
          disabled={busy || !symbol}
          onClick={async () => {
            try {
              setResults(
                await api("securities/search?q=" + encodeURIComponent(symbol)),
              );
              setError("");
            } catch (e) {
              setError(String(e));
            }
          }}
        >
          Search
        </button>
        <button disabled={busy}>
          <Plus size={16} /> Add to watchlist
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {results.length > 0 && (
        <div className="search-results">
          {results.map((r) => (
            <button
              className="secondary"
              key={r.symbol}
              onClick={() => {
                setSymbol(r.symbol);
                setResults([]);
              }}
            >
              {r.symbol} · {r.name}
            </button>
          ))}
        </div>
      )}
      <div className="watch-rows">
        {!rows.length && (
          <Empty>Add a stock, ETF or crypto pair to follow.</Empty>
        )}
        {rows.map((w) => (
          <div className="watch-row" key={w.id}>
            <div>
              <h3>{w.symbol}</h3>
              <small>{w.name}</small>
            </div>
            <div>
              <strong>{unitPrice(w.reference.price, w.currency)}</strong>
              <small>
                {w.reference.stale
                  ? "Needs refresh"
                  : w.currency + " · " + w.reference.session}
              </small>
            </div>
            <span className="watch-setup">
              {w.setup?.status === "QUALIFIED_SETUP"
                ? "Confirmed setup"
                : w.setup?.status === "WATCH"
                  ? "Watching setup"
                  : "Following"}
            </span>
            <button
              className="text-button"
              disabled={busy}
              onClick={() =>
                mutate(
                  "watchlist",
                  { symbol: w.symbol, watch: false },
                  "Removed from watchlist",
                )
              }
            >
              Remove
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
