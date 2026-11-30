import { describe, it, expect } from "vitest";
import { buildQueue } from "../../lib/work-queue";
import type {
  Account,
  BrokerOrder,
  Orders,
  Portfolio,
  Recommendation,
  Holding,
  Run,
} from "../../types";
const at = Date.parse("2026-11-05T15:00:00Z");
const account = (id = "a", checked = true) =>
  ({
    account_id: id,
    account_name: id,
    cash: "1000",
    confirmed_equity: "1000",
    confirmed_at: "2026-11-05T14:00:00Z",
    cash_verified: checked,
  }) as Account;
const portfolio = (accounts = [account()]) =>
  ({ accounts, issues: [] }) as unknown as Portfolio;
const rec = (id = "r", action = "BUY", status = "PENDING_REVIEW") =>
  ({
    id,
    account_id: "a",
    symbol: "CP.TO",
    action,
    status,
    expires_at: "2026-11-05T17:00:00Z",
    remaining_quantity: "2",
    proposal: { thesis: "Controlled research", priority: "NORMAL" },
  }) as Recommendation;
const order = (patch: Partial<BrokerOrder> = {}) =>
  ({
    id: "o",
    account_id: "a",
    intent_id: "i",
    symbol: "CP.TO",
    status: "WORKING",
    order_type: "LIMIT",
    remaining_quantity: "2",
    created_at: "2026-11-05T13:00:00Z",
    reviewed_at: "2026-11-05T13:00:00Z",
    expires_at: null,
    ...patch,
  }) as BrokerOrder;
const cycle = { created_at: "2026-11-05T14:00:00Z" } as Run;
const empty: Orders = { orders: [], intents: [] };
const queue = (
  p = portfolio(),
  recs: Recommendation[] = [],
  orders = empty,
  latest: Run | undefined = undefined,
) => buildQueue(p, recs, orders, latest, at);
describe("one account action queue", () => {
  it("keeps an override review visible even when the AI action is HOLD", () => {
    const holding = {account_id:"a",symbol:"MDA.TO",management_state:{review_required:true,review_id:"current",overridden:true,requires_resolution:false,triggers:[],reasons:["Record a dated override decision"]}} as unknown as Holding;
    const p={...portfolio(),holdings:[holding]};
    const tasks=queue(p,[rec("hold","HOLD")]);
    expect(tasks).toHaveLength(1); expect(tasks[0].kind).toBe("management");
    expect(tasks[0].title).toBe("Review MDA.TO management");
    expect(queue({...p,holdings:[{...holding,management_state:{...holding.management_state!,review_required:false}}]},[rec("hold","HOLD")])).toEqual([]);
  });
  it("keeps review obligations independent of expired advice and sorts urgent exceptions first", () => {
    const base={account_id:"a",management_state:{review_required:true,requires_resolution:false,triggers:[],reasons:["Review management"]}} as unknown as Holding;
    const held=[{...base,symbol:"ETH-CAD",management_state:{...base.management_state!,overridden:false}},{...base,symbol:"CVE.TO",management_state:{...base.management_state!,overridden:true}}];
    const tasks=queue({...portfolio(),holdings:held},[{...rec("old","SELL"),expires_at:"2026-11-05T12:00:00Z"}]);
    expect(tasks.map((task)=>task.title)).toEqual(["Review CVE.TO management","Review ETH-CAD management"]);
  });
  it("accepts verified holdings and cash without a separate broker total", () => {
    const a = { ...account(), confirmed_equity: null };
    expect(queue(portfolio([a]))).toEqual([]);
    expect(queue(portfolio([{ ...a, cash_verified: false }]))[0].kind).toBe(
      "account",
    );
  });
  it("deduplicates shared account checks across multiple recommendations, covering all accounts", () => {
    const result = queue(
      portfolio([account("a", false), account("b", false)]),
      [rec("r1"), rec("r2"), rec("r3")],
    );
    expect(result.filter((t) => t.kind === "account").map((t) => t.id)).toEqual(
      ["account:a", "account:b"],
    );
    expect(result.filter((t) => t.kind === "decision")).toHaveLength(3);
  });
  it("keeps holds, watches, expired research and completed approvals out of the queue", () => {
    const done = { ...rec("done", "BUY", "APPROVED"), remaining_quantity: "0" };
    const expired = { ...rec("old"), expires_at: "2026-11-05T12:00:00Z" };
    expect(
      queue(portfolio(), [
        rec("hold", "HOLD"),
        rec("watch", "WATCH"),
        rec("wait", "NO_TRADE"),
        done,
        expired,
      ]),
    ).toEqual([]);
  });
  it("shows an approved plan until its real order takes over the follow-up", () => {
    const approved = rec("r", "BUY", "APPROVED");
    expect(queue(portfolio(), [approved])[0].kind).toBe("execution");
    const orders = {
      orders: [order()],
      intents: [
        { id: "i", recommendation_id: "r", quantity: "2", side: "BUY" },
      ],
    };
    expect(
      queue(portfolio(), [approved], orders, cycle).map((t) => t.kind),
    ).toEqual(["order"]);
  });
  it("keeps approved execution follow-up visible after the research expires", () => {
    const approved = {
      ...rec("r", "BUY", "APPROVED"),
      expires_at: "2026-11-05T12:00:00Z",
    };
    expect(queue(portfolio(), [approved])[0].kind).toBe("execution");
    expect(queue(portfolio(), [{ ...approved, remaining_quantity: "0" }])).toEqual([]);
  });
  it("keeps recently reviewed orders waiting until a newer cycle asks for an update", () => {
    const orders = {
      ...empty,
      orders: [order({ reviewed_at: "2026-11-05T14:30:00Z" })],
    };
    expect(queue(portfolio(), [], orders, cycle)).toEqual([]);
    expect(
      queue(portfolio(), [], orders, {
        created_at: "2026-11-05T14:45:00Z",
      } as Run)[0].kind,
    ).toBe("order");
  });
  it("does not ask for repeated decisions on standing protection but surfaces an unreviewed expiry", () => {
    expect(
      queue(
        portfolio(),
        [],
        { ...empty, orders: [order({ order_type: "STOP_MARKET" })] },
        cycle,
      ),
    ).toEqual([]);
    const stop = order({
      order_type: "STOP_MARKET",
      expires_at: "2026-11-05T14:30:00Z",
    });
    expect(
      queue(portfolio(), [], { ...empty, orders: [stop] }, cycle)[0].kind,
    ).toBe("order");
    expect(
      queue(
        portfolio(),
        [],
        {
          ...empty,
          orders: [{ ...stop, reviewed_at: "2026-11-05T14:40:00Z" }],
        },
        cycle,
      ),
    ).toEqual([]);
  });
  it("keeps unresolved questions on Overview even with no fresh research", () => {
    const p = {
      ...portfolio(),
      issues: [
        {
          id: "question",
          account_id: "a",
          code: "Q-CP-STOP",
          description: "Confirm actual broker protection",
        },
      ],
    };
    const task = queue(p)[0];
    expect(task.kind).toBe("issue");
    expect(task.title).toBe("Confirm CP protection");
  });
});
