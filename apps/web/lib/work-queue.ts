import type {
  Account,
  Holding,
  BrokerOrder,
  Issue,
  Orders,
  Portfolio,
  Recommendation,
  Run,
} from "@/types";
export type WorkItem =
  | {
      id: string;
      kind: "management";
      title: string;
      detail: string;
      holding: Holding;
      account: Account;
      priority: number;
    }
  | {
      id: string;
      kind: "account";
      title: string;
      detail: string;
      account: Account;
      priority: number;
    }
  | {
      id: string;
      kind: "issue";
      title: string;
      detail: string;
      issue: Issue;
      account?: Account;
      priority: number;
    }
  | {
      id: string;
      kind: "decision" | "execution";
      title: string;
      detail: string;
      rec: Recommendation;
      account: Account;
      priority: number;
    }
  | {
      id: string;
      kind: "order";
      title: string;
      detail: string;
      order: BrokerOrder;
      account: Account;
      priority: number;
    };
export type ManualWork = {
  id: string;
  kind:
    | "add-account"
    | "edit-account"
    | "snapshot"
    | "transaction"
    | "broker-order"
    | "import"
    | "correction"
    | "override";
  title: string;
  account?: Account;
  symbol?: string;
};
export type Task = WorkItem | ManualWork;
export const isTrade = (rec: Recommendation) =>
  ["BUY", "ADD", "SELL", "TRIM"].includes(rec.action);
export const activeOrders = (orders: Orders) =>
  orders.orders.filter(
    (o) =>
      ["WORKING", "PARTIAL"].includes(o.status) &&
      Number(o.remaining_quantity) > 0,
  );
export const accountNeedsCheck = (a: Account) =>
  a.cash === null || !a.confirmed_at || !a.cash_verified;
export function issueTitle(issue: Issue) {
  const symbol = issue.code.match(/Q-([A-Z]+)-/)?.[1];
  if (issue.code.includes("OVERRIDE"))
    return `Decide how to manage ${symbol || "this position"}`;
  if (issue.code.includes("COST"))
    return `Reconcile ${symbol || "the position"} cost basis`;
  if (issue.code.includes("STOP"))
    return `Confirm ${symbol || "the position"} protection`;
  return "Resolve an account question";
}
export function buildQueue(
  p: Portfolio,
  recommendations: Recommendation[],
  orders: Orders,
  latest?: Run,
  at = Date.now(),
): WorkItem[] {
  const tasks: WorkItem[] = [];
  for (const account of p.accounts) {
    if (accountNeedsCheck(account))
      tasks.push({
        id: "account:" + account.account_id,
        kind: "account",
        account,
        priority: 0,
        title: account.confirmed_at
          ? "Confirm your account figures"
          : "Add the current account state",
        detail: account.confirmed_at
          ? "Check cash, quantities and working orders against your broker."
          : "Enter holdings and cash so the advisor can include this account.",
      });
  }
  for (const order of activeOrders(orders)) {
    const account = p.accounts.find((a) => a.account_id === order.account_id);
    if (!account) continue;
    const checked = Date.parse(order.reviewed_at || order.created_at);
    const needsReview = checked < (latest ? Date.parse(latest.created_at) : 0);
    const expired =
      order.expires_at &&
      Date.parse(order.expires_at) <= at &&
      checked < Date.parse(order.expires_at);
    if (expired || (order.order_type !== "STOP_MARKET" && needsReview))
      tasks.push({
        id: "order:" + order.id,
        kind: "order",
        order,
        account,
        priority: 10,
        title: `Update the ${order.symbol} order`,
        detail: expired
          ? "The recorded expiry has passed. Confirm what happened at the broker."
          : `${order.remaining_quantity} units remain unfilled. Confirm its current status.`,
      });
  }
  for (const issue of p.issues)
    tasks.push({
      id: "issue:" + issue.id,
      kind: "issue",
      issue,
      account: p.accounts.find((a) => a.account_id === issue.account_id),
      priority: 20,
      title: issueTitle(issue),
      detail: issue.description,
    });
  for (const holding of p.holdings || p.accounts.flatMap((a) => a.holdings || [])) {
    const state = holding.management_state;
    if (!state?.review_required) continue;
    const account = p.accounts.find((a) => a.account_id === holding.account_id);
    if (!account) continue;
    tasks.push({
      id: "management:" + holding.account_id + ":" + holding.symbol,
      kind: "management", account, holding,
      priority: state.overridden || state.requires_resolution || state.triggers.length > 0 || (state.review_at && Date.parse(state.review_at) <= at) ? 15 : 25,
      title: `Review ${holding.symbol} management`,
      detail: state.reasons?.join(" ") || "Record a dated management decision and the next review.",
    });
  }
  for (const rec of recommendations) {
    if (
      !isTrade(rec) ||
      !["PENDING_REVIEW", "VALIDATING", "DEFERRED", "APPROVED"].includes(
        rec.status,
      ) ||
      (rec.status !== "APPROVED" && Date.parse(rec.expires_at) <= at)
    )
      continue;
    const account = p.accounts.find((a) => a.account_id === rec.account_id);
    if (!account) continue;
    if (rec.status === "APPROVED") {
      if (
        rec.remaining_quantity !== undefined &&
        rec.remaining_quantity !== null &&
        Number(rec.remaining_quantity) <= 0
      )
        continue;
      const intent = orders.intents.find((i) => i.recommendation_id === rec.id);
      if (intent && activeOrders(orders).some((o) => o.intent_id === intent.id))
        continue;
      tasks.push({
        id: "rec:" + rec.id,
        kind: "execution",
        rec,
        account,
        priority: 30,
        title: `Follow up on ${rec.action === "ADD" ? "buy" : rec.action.toLowerCase()} ${rec.symbol}`,
        detail: "Approved. Record what actually happened at your broker.",
      });
    } else
      tasks.push({
        id: "rec:" + rec.id,
        kind: "decision",
        rec,
        account,
        priority: rec.proposal.priority === "HIGH" ? 35 : 40,
        title: `Review ${rec.action.toLowerCase()} ${rec.symbol}`,
        detail: rec.proposal.thesis,
      });
  }
  return tasks.sort(
    (a, b) => a.priority - b.priority || a.id.localeCompare(b.id),
  );
}
