"use client";
import type { Account, Run } from "@/types";
import { ResearchDetails } from "./actions";
import { SourceText } from "./source-text";
export function CycleReport({
  run: r,
  accounts,
  accountId = "",
}: {
  run: Run;
  accounts: Account[];
  accountId?: string;
}) {
  const sources = r.sources || r.context?.source_registry || [];
  return (
    <div className="cycle-report-body">
      <p className="report-summary"><SourceText text={r.result.summary} sources={sources} /></p>
      <h3>Cash plan</h3>
      <p><SourceText text={r.result.cash_plan} sources={sources} /></p>
      <h3>Market context</h3>
      <p><SourceText text={r.result.market_assessment} sources={sources} /></p>
      <h3>Strategy review</h3>
      <p><SourceText text={r.result.strategy_review} sources={sources} /></p>
      <p>
        <strong>Next review:</strong> <SourceText text={r.result.next_review} sources={sources} />
      </p>
      {r.result.data_gaps.length > 0 && (
        <>
          <h3>Evidence gaps</h3>
          <ul>
            {r.result.data_gaps.map((gap, i) => (
              <li key={i}><SourceText text={gap} sources={sources} /></li>
            ))}
          </ul>
        </>
      )}
      {r.result.watchlist_notes.map((note, i) => (
        <p key={i}>
          <SourceText text={note.text} sources={sources} /> {note.inference && <small>Inference. </small>}
          {note.source_url && (
            <a href={note.source_url} target="_blank" rel="noreferrer">
              Source
            </a>
          )}
        </p>
      ))}
      {r.result.actions
        ?.filter((a) => !accountId || a.account_id === accountId)
        .map((a) => (
          <details className="record-detail" key={a.account_id + a.ticker}>
            <summary>
              {a.action} {a.ticker}
              <small>
                {
                  accounts.find(
                    (account) => account.account_id === a.account_id,
                  )?.account_name
                }
              </small>
            </summary>
            <p><SourceText text={a.thesis} sources={sources} /></p>
            <ResearchDetails proposal={a} sources={sources} />
          </details>
        ))}
      <small>
        {r.model} / {r.reasoning_effort} reasoning. Research is separate from
        execution.
      </small>
    </div>
  );
}
