import type { SourceHealth } from "@/types";
import { stamp } from "@/lib/api";

export function SourceHealthPanel({ health }: { health: SourceHealth }) {
  const unavailable = health.sources.filter((source) =>
    !["OK", "EMPTY"].includes(source.status) || source.stale || source.publication_stale,
  );
  return (
    <details aria-label="Research source health">
      <summary>Research source health</summary>
      {health.sources.length ? (
        <p>
          {health.sources.length} tracked feeds; {unavailable.length} need attention.
          {" "}Checked {stamp(health.checked_at)}.
        </p>
      ) : (
        <p>No feed checks recorded yet. Run a cycle to populate source diagnostics.</p>
      )}
      <p className="muted">
        A successful feed check confirms retrieval. Empty results, stale data and
        missing issuer coverage still require judgment in each research review.
      </p>
      {health.sources.length > 0 && (
        <div className="table-scroll">
          <table>
            <thead><tr><th>Symbol / feed</th><th>Status</th><th>Last success</th><th>Latest publication</th></tr></thead>
            <tbody>
              {health.sources.map((source) => (
                <tr key={source.security_id + ":" + source.feed}>
                  <td>
                    {source.symbol} / {source.feed.replaceAll("_", " ")}
                    {" "}<a href={source.source_url} target="_blank" rel="noreferrer">Source</a>
                  </td>
                  <td>
                    {source.status.replaceAll("_", " ")}{source.stale && " / retrieval stale"}{source.publication_stale && " / old publication"}
                    {source.error && ` / ${source.error.category.replaceAll("_", " ")}`}
                  </td>
                  <td>{stamp(source.last_success_at)}</td>
                  <td>{stamp(source.latest_published_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}
