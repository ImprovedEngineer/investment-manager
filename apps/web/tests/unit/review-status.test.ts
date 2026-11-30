import { describe, it, expect } from "vitest";
import { latestAdviceJob, reviewStatus } from "../../lib/review-status";
import type { Job, Run } from "../../types";
const review = (dates: Record<string, string>) => ({id:"r",created_at:"2026-11-11T22:00:00Z",validity:{by_account:dates,strategy_current:true}}) as Run;
describe("session-aware review status", () => {
  it("retains postmarket advice through the following trading session", () => {
    expect(reviewStatus(review({a:"2026-11-12T21:00:00Z"}), [], "a", Date.parse("2026-11-12T14:30:00Z")).state).toBe("CURRENT");
  });
  it("expires midday advice at session close, even before twelve hours", () => {
    const run={...review({a:"2026-11-12T21:00:00Z"}),created_at:"2026-11-12T16:50:00Z"};
    expect(reviewStatus(run, [], "a", Date.parse("2026-11-12T21:01:00Z")).state).toBe("EXPIRED");
  });
  it("distinguishes mixed stock and crypto validity by account", () => {
    const run=review({a:"2026-11-12T21:00:00Z",b:"2026-11-13T16:50:00Z"});
    const at=Date.parse("2026-11-12T22:00:00Z");
    expect(reviewStatus(run,[],"",at).state).toBe("PARTIAL");
    expect(reviewStatus(run,[],"a",at).state).toBe("EXPIRED");
    expect(reviewStatus(run,[],"b",at).state).toBe("CURRENT");
  });
  it("never invents a twelve-hour validity for missing metadata or old policy", () => {
    expect(reviewStatus({id:"r",created_at:new Date().toISOString()} as Run,[]).state).toBe("UNKNOWN");
    expect(reviewStatus({...review({a:"2099-01-01T00:00:00Z"}),validity:{by_account:{a:"2099-01-01T00:00:00Z"},strategy_current:false}},[]).state).toBe("EXPIRED");
  });
  it("shows the newer scheduled failure instead of an older manual success", () => {
    const jobs=[{id:"old",kind:"ADVISOR_RUN",created_at:"2026-11-12T16:00:00Z",params:{},status:"COMPLETED"},{id:"daily",kind:"DAILY_ANALYSIS",created_at:"2026-11-12T21:45:00Z",params:{},status:"FAILED"},{id:"other",kind:"PORTFOLIO_REVALUATION",created_at:"2026-11-12T22:00:00Z",params:{},status:"FAILED"}] as Job[];
    expect(latestAdviceJob(jobs)?.id).toBe("daily");
    expect(latestAdviceJob([...jobs,{id:"refresh",kind:"DAILY_ANALYSIS",created_at:"2026-11-12T23:00:00Z",status:"FAILED",params:{ai_requested:false}} as Job])?.id).toBe("daily");
  });
});
