import type { Readiness } from "@/types";
import { stamp } from "@/lib/api";

const categories = [
  ["research", "Research evidence"], ["account", "Account facts"],
  ["strategy", "Strategy and capacity"], ["execution", "Execution checks"],
  ["management", "Management decision"], ["history", "History limitations"],
] as const;
const label = (status: string) => status.toLowerCase().replaceAll("_", " ");

export function ReadinessPanel({ readiness, historical = false }: { readiness: Readiness; historical?: boolean }) {
  return <section aria-label="Decision readiness" className="checks">
    <strong>{readiness.overall === "INFORMATIONAL" ? "Informational review" : label(readiness.overall)}</strong>
    <p>{historical ? "Checks when this review was saved" : "Current decision checks"}</p>
    <dl>{categories.map(([key, title]) => {
      const group = readiness[key];
      if (!group) return null;
      return <div key={key}>
        <dt>{title}: {label(group.status)}</dt>
        <dd>
          {key === "research" && group.public_coverage && <small>Public checks: {label(group.public_coverage)}. {group.quality && `Evidence quality: ${label(group.quality)}.`}</small>}
          {key === "management" && group.review_at && <small>Review {stamp(group.review_at)}.</small>}
          {group.gaps?.length > 0 && <ul>{group.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul>}
        </dd>
      </div>;
    })}</dl>
    <small>{historical ? "These are saved review requests. Current account and management checks may have resolved them." : "Research, account facts and owner decisions are separate checks. Trade approval uses the current backend validation."}</small>
  </section>;
}
