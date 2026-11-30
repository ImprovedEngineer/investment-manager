"use client";
import { useState, useEffect, useRef, type MouseEvent } from "react";
import { usePathname } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTheme } from "next-themes";
import {
  Play,
  LoaderCircle,
  Sun,
  Moon,
  Settings2,
  LayoutDashboard,
  Wallet,
  Bookmark,
  History as HistoryIcon,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  X,
  ArrowRight,
  SlidersHorizontal,
  ShieldCheck,
  MessageSquare,
  Receipt,
  ChartNoAxesCombined,
} from "lucide-react";
import { api, money, unitPrice, requestId, stamp } from "@/lib/api";
import type {
  Holding,
  Job,
  Orders,
  Portfolio,
  Recommendation,
  Run,
  Watch,
} from "@/types";
import { activeOrders, buildQueue, type Task } from "@/lib/work-queue";
import { latestAdviceJob, reviewStatus } from "@/lib/review-status";
import { Dialog } from "./primitives";
import { SettingsForm } from "@/features/forms";
import { WorkEditor } from "@/features/work-items";
import { AccountsPanel } from "@/features/accounts";
import { Watchlist } from "@/features/watchlist";
import { History } from "@/features/history";
import { CycleReport } from "@/features/cycle-report";
const emptyOrders: Orders = { orders: [], intents: [] };
const tabs = [
  { path: "/", label: "Overview", icon: LayoutDashboard },
  { path: "/portfolio", label: "Portfolio", icon: Wallet },
  { path: "/watchlist", label: "Watchlist", icon: Bookmark },
  { path: "/history", label: "History", icon: HistoryIcon },
];
function taskStyle(task: Task) {
  if (task.kind === "account")
    return { icon: ShieldCheck, label: "Account check" };
  if (task.kind === "issue")
    return { icon: MessageSquare, label: "Account question" };
  if (task.kind === "decision")
    return { icon: ChartNoAxesCombined, label: "Decision" };
  if (task.kind === "management") return { icon: ShieldCheck, label: "Management review" };
  if (task.kind === "order" || task.kind === "execution")
    return { icon: Receipt, label: "Execution" };
  return { icon: SlidersHorizontal, label: "Account management" };
}
export function Workspace() {
  const path = usePathname();
  const tab = tabs.find((t) => t.path === path) || tabs[0];
  const overview = tab.path === "/";
  const client = useQueryClient();
  const { theme, setTheme } = useTheme();
  const [scope, setScope] = useState("");
  const [dialog, setDialog] = useState<"report" | "settings" | null>(null);
  const [holding, setHolding] = useState<Holding | null>(null);
  const [manual, setManual] = useState<Task | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(
    null,
  );
  const [runKey, setRunKey] = useState(requestId);
  const taskRef = useRef<HTMLElement>(null);
  const p = useQuery({
    queryKey: ["portfolio"],
    queryFn: () => api<Portfolio>("portfolio"),
    refetchInterval: 15000,
  });
  const recs = useQuery({
    queryKey: ["actions"],
    queryFn: () => api<Recommendation[]>("recommendations"),
    refetchInterval: 5000,
  });
  const runs = useQuery({
    queryKey: ["runs"],
    queryFn: () => api<Run[]>("runs"),
    refetchInterval: 5000,
  });
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Job[]>("jobs"),
    refetchInterval: 4000,
  });
  const orders = useQuery({
    queryKey: ["orders"],
    queryFn: () => api<Orders>("orders"),
    refetchInterval: 5000,
  });
  const watch = useQuery({
    queryKey: ["watchlist"],
    queryFn: () => api<Watch[]>("watchlist"),
    enabled: tab.path === "/watchlist",
  });
  function navigate(href: string) {
    if (path !== href) window.history.pushState(null, "", href);
  }
  function follow(event: MouseEvent<HTMLAnchorElement>, href: string) {
    if (
      event.button === 0 &&
      !event.metaKey &&
      !event.ctrlKey &&
      !event.shiftKey &&
      !event.altKey
    ) {
      event.preventDefault();
      navigate(href);
    }
  }
  async function mutate(url: string, body: unknown, message = "Saved") {
    setBusy(true);
    setNotice(null);
    try {
      const result = await api(url, body);
      let checkError = false;
      if (
        /^(transactions|statements|reconciliations|evidence-checks|accounts\/|issues\/|positions\/|orders|imports\/.*\/apply|recommendations\/.*\/decision)/.test(
          url,
        )
      ) {
        try {
          await api("recommendations/revalidate", {});
        } catch {
          checkError = true;
        }
      }
      setNotice({
        text: checkError
          ? "Saved. Some checks could not refresh; run a fresh cycle before acting."
          : message,
        error: checkError,
      });
      await client.invalidateQueries();
      return result;
    } catch (e) {
      setNotice({
        text: e instanceof Error ? e.message : String(e),
        error: true,
      });
      return null;
    } finally {
      setBusy(false);
    }
  }
  function focus(id: string) {
    setFocusId(id);
    navigate("/");
    requestAnimationFrame(() =>
      taskRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }),
    );
  }
  function openTask(task: Task) {
    setManual(task);
    focus(task.id);
  }
  function done() {
    setManual(null);
    setFocusId(null);
  }
  async function runCycle(accountId = scope) {
    if (
      await mutate(
        "runs",
        { idempotency_key: runKey, account_id: accountId || null },
        "Cycle started. Your plan will appear here when it is ready.",
      )
    )
      setRunKey(requestId());
  }
  const latest = (runs.data || []).find(
    (r) =>
      !scope ||
      r.result.actions?.some((a) => a.account_id === scope) ||
      (recs.data || []).some(
        (a) => a.run_id === r.id && a.account_id === scope,
      ),
  );
  const queue = p.data
    ? buildQueue(
        p.data,
        recs.data || [],
        orders.data || emptyOrders,
        runs.data?.[0],
      )
    : [];
  const items: Task[] = manual
    ? [manual, ...queue.filter((t) => t.id !== manual.id)]
    : queue;
  const active = items.find((t) => t.id === focusId);
  const waiting = activeOrders(orders.data || emptyOrders).filter(
    (o) => !queue.some((t) => t.id === "order:" + o.id),
  );
  const pending = jobs.data?.find((j) =>
    ["QUEUED", "RUNNING"].includes(j.status),
  );
  const latestJob = latestAdviceJob(jobs.data || [], scope);
  const validity = reviewStatus(latest, recs.data || [], scope);
  const fresh = validity.state === "CURRENT" || validity.state === "PARTIAL";
  const error =
    p.error || recs.error || orders.error || runs.error || jobs.error;
  const queueReady =
    !!(p.data && recs.data && orders.data && runs.data && jobs.data) && !error;
  useEffect(() => {
    if (focusId && !items.some((t) => t.id === focusId)) setFocusId(null);
  }, [focusId, items]);
  if (!p.data)
    return (
      <main className="initial">
        <h1>Stock Advisor</h1>
        <p role={error ? "alert" : "status"}>
          {error?.message || "Loading your workspace..."}
        </p>
      </main>
    );
  const data = p.data;
  const selected = data.accounts.find((a) => a.account_id === scope);
  const currency = selected?.currency || data.reporting_currency || "CAD";
  const value = selected ? selected.market_value : data.totals.market_value;
  const cash = selected ? selected.cash : data.totals.cash;
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a href="/" className="brand" onClick={(e) => follow(e, "/")}>
          <span className="brand-mark">
            <ChartNoAxesCombined size={17} />
          </span>
          Stock Advisor
        </a>
        <p className="nav-caption">WORKSPACE</p>
        <nav aria-label="Workspace">
          {tabs.map((t) => (
            <a
              key={t.path}
              href={t.path}
              aria-current={tab.path === t.path ? "page" : undefined}
              onClick={(e) => follow(e, t.path)}
            >
              <t.icon size={17} />
              <span>{t.label}</span>
              {t.path === "/" && queue.length > 0 && (
                <small className="nav-count" aria-hidden="true">
                  {queue.length}
                </small>
              )}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="local-label">
            <span />
            Personal workspace<small>Local / on demand</small>
          </div>
          <div className="sidebar-tools">
            <button
              className="quiet-button"
              onClick={() => setDialog("settings")}
            >
              <Settings2 size={16} />
              Settings
            </button>
            <button
              className="icon"
              aria-label="Toggle theme"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            >
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </button>
          </div>
        </div>
      </aside>
      <div className="workspace-content">
        <header className="workspace-bar">
          <span>{tab.label}</span>
          <span className="workspace-status">
            <i />
            Local workspace
          </span>
        </header>
        <main className={"main " + (overview ? "overview" : "records-page")}>
          <div className="page-heading">
            <div>
              <h1>{tab.label}</h1>
              <p className="muted">
                {overview
                  ? "Your day-to-day investing, in one place."
                  : tab.path === "/portfolio"
                    ? "Your accounts, holdings and recorded balances."
                    : tab.path === "/watchlist"
                      ? "Ideas to review with your next advisor cycle."
                      : "Past cycles and the activity behind your portfolio."}
              </p>
            </div>
            {overview && (
              <select
                value={scope}
                aria-label="Cycle account scope"
                onChange={(e) => setScope(e.target.value)}
              >
                <option value="">All accounts</option>
                {data.accounts.map((a) => (
                  <option key={a.account_id} value={a.account_id}>
                    {a.account_name}
                  </option>
                ))}
              </select>
            )}
          </div>
          {notice && (
            <div
              role={notice.error ? "alert" : "status"}
              className={"notice " + (notice.error ? "error" : "")}
            >
              <span>{notice.text}</span>
              <button
                className="icon"
                aria-label="Dismiss notification"
                onClick={() => setNotice(null)}
              >
                <X size={15} />
              </button>
            </div>
          )}
          {error && (
            <p className="notice error" role="alert">
              {error.message}
            </p>
          )}
          {overview ? (
            <>
              <div className="portfolio-glance">
                <div>
                  <span>
                    Portfolio value <small>{currency}</small>
                  </span>
                  <strong data-testid="portfolio-value">
                    {money(value, currency)}
                  </strong>
                </div>
                <div>
                  <span>
                    Available cash <small>{currency}</small>
                  </span>
                  <strong>{money(cash, currency)}</strong>
                </div>
                <a href="/portfolio" onClick={(e) => follow(e, "/portfolio")}>
                  {data.accounts.length}{" "}
                  {data.accounts.length === 1 ? "account" : "accounts"}
                  <ArrowUpRight size={13} />
                </a>
              </div>
              <section
                className="advisor-panel"
                aria-labelledby="advisor-title"
              >
                <div className="advisor-symbol">
                  <ChartNoAxesCombined size={20} />
                </div>
                <div className="advisor-copy">
                  <h2 id="advisor-title">What should you do next?</h2>
                  <p>
                    Review your holdings, find opportunities and get a clear
                    plan.
                  </p>
                  {pending ? (
                    <small className="research-progress" role="status">
                      <LoaderCircle className="spin" size={13} />
                      {pending.progress}
                    </small>
                  ) : (
                    <small>
                      {latest
                        ? "Last cycle: " + stamp(latest.created_at)
                        : "Ready when you are."}
                    </small>
                  )}
                </div>
                <button
                  className="cycle-start"
                  disabled={busy || !!pending}
                  onClick={() => runCycle()}
                >
                  {pending ? (
                    <LoaderCircle size={15} className="spin" />
                  ) : (
                    <Play size={13} fill="currentColor" />
                  )}
                  {pending ? "Running" : "Run cycle"}
                </button>
              </section>
              {!pending && latestJob?.status === "FAILED" && (
                <details className="cycle-failure">
                  <summary>The last cycle did not finish</summary>
                  <p>{latestJob.error}</p>
                </details>
              )}
              {latest && fresh ? (
                <section className="latest-plan">
                  <div className="section-heading">
                    <h2>Latest review</h2>
                    <button
                      className="text-button"
                      onClick={() => setDialog("report")}
                    >
                      Full report
                      <ArrowUpRight size={13} />
                    </button>
                  </div>
                  <p>{latest.result.summary}</p>
                  <small>Reviewed {stamp(latest.created_at)}. {validity.state === "PARTIAL"
                    ? "Some advice has expired; use current account and management checks before acting."
                    : `Advice valid through ${stamp(validity.until)}; approval and broker checks remain separate.`}</small>
                </section>
              ) : (
                latest && (
                  <div className="past-cycle">
                    <span>Run a new cycle for current recommendations.</span>
                    <a href="/history" onClick={(e) => follow(e, "/history")}>
                      Past reports
                      <ArrowRight size={13} />
                    </a>
                  </div>
                )
              )}
              <section
                className="attention-section"
                aria-labelledby="attention-title"
              >
                <div className="section-heading">
                  <h2 id="attention-title">
                    Needs attention{" "}
                    <span className="count">{items.length}</span>
                  </h2>
                  {scope && <small>Across all accounts</small>}
                </div>
                {items.length > 0 ? (
                  <div className="attention-list">
                    {items.map((task) => {
                      const style = taskStyle(task);
                      const expanded = active?.id === task.id;
                      return (
                        <div
                          key={task.id}
                          className={
                            "attention-item " + (expanded ? "expanded" : "")
                          }
                        >
                          <button
                            className="attention-row"
                            disabled={busy}
                            aria-expanded={expanded}
                            aria-controls={"task-" + task.id}
                            onClick={() =>
                              expanded ? setFocusId(null) : focus(task.id)
                            }
                          >
                            <span className="task-icon">
                              <style.icon size={17} />
                            </span>
                            <span className="task-label">
                              <strong>{task.title}</strong>
                              <small>
                                {task.account?.account_name || "Workspace"}
                              </small>
                            </span>
                            <span className="task-kind">{style.label}</span>
                            {expanded ? (
                              <ChevronDown size={16} />
                            ) : (
                              <ChevronRight size={16} />
                            )}
                          </button>
                          {expanded && (
                            <article
                              className="work-editor"
                              id={"task-" + task.id}
                              ref={taskRef}
                              aria-label="Current step"
                            >
                              <div className="editor-heading">
                                <h3>{task.title}</h3>
                                <button
                                  className="icon"
                                  aria-label="Close current step"
                                  onClick={() =>
                                    manual?.id === task.id
                                      ? done()
                                      : setFocusId(null)
                                  }
                                >
                                  <X size={16} />
                                </button>
                              </div>
                              <WorkEditor
                                key={task.id}
                                task={task}
                                portfolio={data}
                                orders={orders.data || emptyOrders}
                                recommendations={recs.data || []}
                                busy={busy}
                                mutate={mutate}
                                done={() => {
                                  if (task.kind === "decision") {
                                    setManual(null);
                                    setFocusId(task.id);
                                  } else done();
                                }}
                                focus={focus}
                                runCycle={() => {
                                  const accountId =
                                    task.account?.account_id || "";
                                  setScope(accountId);
                                  void runCycle(accountId);
                                }}
                              />
                            </article>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="caught-up">
                    {queueReady ? (
                      <>
                        <Check size={18} />
                        <div>
                          <h3>
                            {pending
                              ? "Your checks are complete. The cycle is still running."
                              : "You are all caught up."}
                          </h3>
                          <p>
                            {fresh
                              ? "Nothing else needs your response for this cycle."
                              : "Run a cycle whenever you want a fresh review."}
                          </p>
                        </div>
                      </>
                    ) : (
                      <p role="status">
                        {error
                          ? "Refresh to load all outstanding actions."
                          : "Loading your actions..."}
                      </p>
                    )}
                  </div>
                )}
              </section>
              <div className="overview-note">
                <ShieldCheck size={13} />
                <span>
                  Approve here. Place orders at your broker. Record confirmed
                  fills.
                </span>
              </div>
            </>
          ) : tab.path === "/portfolio" ? (
            <>
              <AccountsPanel
                portfolio={data}
                openTask={openTask}
                inspect={setHolding}
                refreshValuation={(account) => { if (!busy && !pending) void mutate("jobs", {kind: "PORTFOLIO_REVALUATION", account_id: account.account_id, idempotency_key: requestId()}, "Refreshing public prices and recording actual valuations; no paid research."); }}
              />
              {waiting.length > 0 && (
                <section className="waiting-section">
                  <div className="section-heading">
                    <h2>
                      Working orders{" "}
                      <span className="count">{waiting.length}</span>
                    </h2>
                    <small>Waiting at the broker</small>
                  </div>
                  {waiting.map((o) => {
                    const account = data.accounts.find(
                      (a) => a.account_id === o.account_id,
                    );
                    return (
                      account && (
                        <div className="waiting-row" key={o.id}>
                          <span>
                            <strong>
                              {o.side} {o.remaining_quantity} {o.symbol}
                            </strong>
                            <small>
                              {account.account_name} /{" "}
                              {o.order_type.replaceAll("_", " ")}
                            </small>
                          </span>
                          <button
                            className="secondary"
                            onClick={() =>
                              openTask({
                                id: "order:" + o.id,
                                kind: "order",
                                order: o,
                                account,
                                priority: 10,
                                title: "Update the " + o.symbol + " order",
                                detail: "Record the actual broker outcome.",
                              })
                            }
                          >
                            Update order
                          </button>
                        </div>
                      )
                    );
                  })}
                </section>
              )}
            </>
          ) : tab.path === "/watchlist" ? (
            watch.error ? (
              <p role="alert">{watch.error.message}</p>
            ) : watch.isPending ? (
              <p role="status">Loading watchlist...</p>
            ) : (
              <Watchlist rows={watch.data || []} busy={busy} mutate={mutate} />
            )
          ) : (
            <History accounts={data.accounts} accountId="" />
          )}
        </main>
      </div>
      {dialog && (
        <Dialog
          title={dialog === "settings" ? "Advisor settings" : "Cycle report"}
          onClose={() => setDialog(null)}
          wide
        >
          {dialog === "settings" ? (
            <SettingsForm
              mutate={mutate}
              busy={busy}
              done={() => setDialog(null)}
            />
          ) : (
            latest && (
              <CycleReport
                run={latest}
                accounts={data.accounts}
                accountId={scope}
              />
            )
          )}
        </Dialog>
      )}
      {holding && (
        <Dialog title={holding.symbol} onClose={() => setHolding(null)}>
          <div className="detail-body">
            <p>{holding.name}</p>
            <dl className="ticket">
              <div>
                <dt>Quantity</dt>
                <dd>{holding.quantity}</dd>
              </div>
              <div>
                <dt>Average cost ({holding.account_currency})</dt>
                <dd>
                  {unitPrice(holding.average_cost, holding.account_currency)}
                </dd>
              </div>
              <div>
                <dt>Reference price</dt>
                <dd>{unitPrice(holding.price, holding.currency)}</dd>
              </div>
              <div>
                <dt>Role</dt>
                <dd>{holding.sleeve}</dd>
              </div>
            </dl>
            <a href={holding.source_url} target="_blank" rel="noreferrer">
              Price source
            </a>
            {holding.management_state && (
              <section aria-label="Current management review">
                <h3>Current management review</h3>
                <p>{holding.management_state.status.replaceAll("_", " ")}</p>
                <p>
                  Effective stop {unitPrice(holding.management_state.stop, holding.currency)}
                  {" / "}{holding.management_state.stop_trigger_basis.replaceAll("_", " ").toLowerCase()}.
                  {" "}{holding.management_state.target_is_exit ? "Fixed exit target" : "Review target"}
                  {" "}{unitPrice(holding.management_state.target, holding.currency)}.
                </p>
                {holding.management_state.triggers.length > 0 && (
                  <p>Observed triggers: {holding.management_state.triggers.map((trigger) => trigger.replaceAll("_", " ").toLowerCase()).join(", ")}.</p>
                )}
                {holding.management_state.ambiguity.map((reason) => <p key={reason}>{reason}</p>)}
                {holding.management_state.latest_human_decision && (
                  <p>
                    Latest owner decision: {holding.management_state.latest_human_decision.status}
                    {" "}{holding.management_state.latest_human_decision.action}, {stamp(holding.management_state.latest_human_decision.decided_at)}.
                    {" "}{holding.management_state.latest_human_decision.reason}
                  </p>
                )}
                <small>{holding.management_state.note}</small>
                {holding.management_state.current_amendment && <p>Current purpose: {holding.management_state.current_amendment.purpose}. {holding.management_state.current_amendment.horizon}. Review {stamp(holding.management_state.current_amendment.review_at)}.</p>}
                <button className="secondary" onClick={() => {
                  const account = data.accounts.find((a) => a.account_id === holding.account_id);
                  if (account) { setHolding(null); openTask({ id: "override:" + holding.account_id + ":" + holding.symbol, kind: "override", symbol: holding.symbol, account, title: `Review ${holding.symbol} management` }); }
                }}>Review management terms</button>
              </section>
            )}
            {holding.plan && (
              <details>
                <summary>Frozen management plan</summary>
                <pre>{JSON.stringify(holding.plan, null, 2)}</pre>
              </details>
            )}
          </div>
        </Dialog>
      )}
    </div>
  );
}
