"use client";
import { Tag } from "@/components/primitives";
import type { Recommendation, Proposal, SourceReference } from "@/types";
import { money, unitPrice } from "@/lib/api";
import { SourceText } from "./source-text";
import { ReadinessPanel } from "./readiness";
export function Ticket({ rec }: { rec: Recommendation }) {
  const t = rec.validation;
  return (
    <>
    {t.readiness && <ReadinessPanel readiness={t.readiness} />}
    <dl className="ticket">
      <div>
        <dt>Proposed quantity</dt>
        <dd>{Number(t.quantity) > 0 ? t.quantity : "Pending checks"}</dd>
      </div>
      <div>
        <dt>Reference price</dt>
        <dd>{unitPrice(t.entry, t.currency)}</dd>
      </div>
      {t.capital_required !== null && (
        <div>
          <dt>Estimated cost</dt>
          <dd>{money(t.capital_required, t.account_currency)}</dd>
        </div>
      )}
      {t.stop !== null && (
        <div>
          <dt>Stop / review target</dt>
          <dd>
            {unitPrice(t.stop, t.currency)} / {unitPrice(t.target, t.currency)}
          </dd>
        </div>
      )}
    </dl>
    </>
  );
}
export function ResearchDetails({ proposal: p, sources = [] }: { proposal: Proposal; sources?: SourceReference[] }) {
  return (
    <details className="research-sections">
      <summary>
        Why this recommendation? <span>Evidence, risk and management</span>
      </summary>
      <p><SourceText text={p.thesis} sources={sources} /></p>
      <h3>Entry conditions</h3>
      <p><SourceText text={p.entry_conditions} sources={sources} /></p>
      <h3>When the idea breaks</h3>
      <p><SourceText text={p.invalidation} sources={sources} /></p>
      <h3>Managing the position</h3>
      <p><SourceText text={p.profit_management || p.holding_period} sources={sources} /></p>
      {p.readiness && <ReadinessPanel readiness={p.readiness} historical />}
      <small>
        {p.research_status} / {p.evidence_quality} evidence
      </small>
      {p.supporting_evidence.map((c, i) => (
        <p key={i}>
          <SourceText text={c.text} sources={sources} /> {c.inference && <Tag>Inference</Tag>}{" "}
          {c.source_url && (
            <a href={c.source_url} target="_blank" rel="noreferrer">
              Source
            </a>
          )}
        </p>
      ))}
      <h3>Counterarguments</h3>
      <ul>
        {p.counterarguments.map((v, i) => (
          <li key={i}><SourceText text={v} sources={sources} /></li>
        ))}
      </ul>
      <h3>Risks</h3>
      <ul>
        {p.risks.map((v, i) => (
          <li key={i}><SourceText text={v} sources={sources} /></li>
        ))}
      </ul>
      {p.missing_information.length > 0 && (
        <>
          <h3>Requests recorded in this review</h3>
          <ul>
            {p.missing_information.map((v, i) => (
              <li key={i}><SourceText text={v} sources={sources} /></li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}
