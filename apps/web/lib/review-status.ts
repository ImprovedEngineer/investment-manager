import type { Job, Recommendation, Run } from "@/types";

export function latestAdviceJob(jobs: Job[], scope = ""): Job | undefined {
  return jobs.filter((job) => ["ADVISOR_RUN", "RESEARCH_SECURITY", "DAILY_ANALYSIS", "WEEKLY_ANALYSIS"].includes(job.kind)
    && job.params.ai_requested !== false
    && (!scope || !job.params.account_id || job.params.account_id === scope))
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

export function reviewStatus(run: Run | undefined, recommendations: Recommendation[], scope = "", at = Date.now()) {
  if (!run || run.validity?.strategy_current === false) return { state: "EXPIRED", until: null } as const;
  const metadata = run.validity?.by_account;
  const dates = metadata
    ? Object.entries(metadata).filter(([account]) => !scope || account === scope).map(([, value]) => value)
    : recommendations.filter((rec) => rec.run_id === run.id && (!scope || rec.account_id === scope)).map((rec) => rec.expires_at);
  const times = dates.map(Date.parse).filter(Number.isFinite);
  if (!times.length) return { state: "UNKNOWN", until: null } as const;
  const current = times.filter((time) => time > at).length;
  return { state: current === times.length ? "CURRENT" : current ? "PARTIAL" : "EXPIRED", until: new Date(Math.min(...times)).toISOString() } as const;
}
