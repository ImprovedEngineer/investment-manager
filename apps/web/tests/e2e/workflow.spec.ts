import { test, expect } from "@playwright/test";

test("approve, record an actual fill and confirm once, all inline on Overview", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Overview", exact: true }),
  ).toBeVisible();
  const step = page.getByRole("article", { name: "Current step" });
  await expect(step).toHaveCount(0);
  await expect(
    page.locator(".attention-row").filter({ hasText: "Review buy CP.TO" }),
  ).toBeVisible();
  const initial = await (await page.request.get("/api/portfolio")).json();
  await page.request.post("/api/reconciliations", {
    headers: { Origin: new URL(page.url()).origin },
    data: {
      account_id: initial.accounts[0].account_id,
      as_of: new Date().toISOString(),
      reported_cash: "10000",
      reported_equity: "10000",
      positions_match: false,
      orders_verified: true,
      note: "Controlled mismatch before approval",
    },
  });
  await page.request.post("/api/recommendations/revalidate", {
    data: {},
    headers: { Origin: new URL(page.url()).origin },
  });
  await page.reload();
  await page
    .locator(".attention-row")
    .filter({ hasText: "Confirm your account figures" })
    .click();
  await expect(
    step.getByRole("heading", { name: "Confirm your account figures" }),
  ).toBeVisible();
  await step.getByRole("checkbox").check();
  await step.getByRole("button", { name: "Confirm these figures" }).click();
  const confirmation = await (await page.request.get("/api/activity")).json();
  expect(confirmation.reconciliations[0].reported_equity).toBeNull();
  await page
    .locator(".attention-row")
    .filter({ hasText: "Review buy CP.TO" })
    .click();
  await expect(
    step.getByRole("button", { name: "Approve action" }),
  ).toBeEnabled();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const before = await (await page.request.get("/api/portfolio")).json();
  expect(Number(before.accounts[0].cash)).toBe(10000);
  await step.getByRole("button", { name: "Approve action" }).click();
  await expect(page.getByRole("status")).toContainText("Action approved");
  const approved = await (await page.request.get("/api/portfolio")).json();
  expect(approved.holdings).toHaveLength(0);
  expect(Number(approved.accounts[0].cash)).toBe(10000);
  await step
    .getByRole("button", { name: "Record completed trade", exact: true })
    .click();
  await step
    .getByLabel("Price for one share (CAD)", {
      exact: true,
    })
    .fill("101.25");
  await step
    .getByRole("checkbox", { name: "My broker charged an extra trading fee" })
    .check();
  await step
    .getByLabel("Extra trading charge (CAD)", { exact: true })
    .fill("0.25");
  await expect(step.getByRole("region", { name: "Trade total" })).toContainText(
    "$101.50",
  );
  await step
    .locator("summary")
    .filter({ hasText: "Receipt number or note" })
    .click();
  await step
    .getByLabel("Trade confirmation number (optional)")
    .fill("e2e-confirmed-fill");
  await step
    .getByRole("button", { name: "Save this purchase", exact: true })
    .click();
  await expect(page.getByRole("status")).toContainText("Trade saved");
  const after = await (await page.request.get("/api/portfolio")).json();
  expect(after.holdings[0].symbol).toBe("CP.TO");
  expect(Number(after.accounts[0].cash)).toBe(9898.5);
  await page
    .locator(".attention-row")
    .filter({ hasText: "Confirm your account figures" })
    .click();
  await expect(
    step.getByRole("heading", { name: "Confirm your account figures" }),
  ).toBeVisible();
  await step.getByRole("checkbox").check();
  await step.getByRole("button", { name: "Confirm these figures" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Related action checks updated",
  );
  await expect(page.getByRole("article", { name: "Current step" })).toHaveCount(
    0,
  );
  await page.getByRole("link", { name: "History", exact: true }).click();
  await expect(page).toHaveURL(/\/history$/);
  await page.getByRole("button", { name: "Transactions", exact: true }).click();
  await expect(
    page.locator(".history-row").filter({ hasText: "Bought 1 / CP.TO" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("main")
      .getByRole("button", { name: /Reverse|Resolve|Record actual/ }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await page.getByRole("button", { name: "Run cycle", exact: true }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "OPENAI_API_KEY" }),
  ).toBeVisible();
});

test("add crypto account, dated balances and watchlist without inventing trades", async ({
  page,
}) => {
  await page.goto("/portfolio");
  await expect(page).toHaveURL(/\/portfolio$/);
  await page.getByRole("button", { name: "Add account", exact: true }).click();
  const step = page.getByRole("article", { name: "Current step" });
  await step.getByLabel("Account name", { exact: true }).fill("Crypto E2E");
  await step.getByLabel("Account type", { exact: true }).selectOption("CRYPTO");
  await step
    .getByLabel("Broker or platform", { exact: true })
    .fill("Test exchange");
  await step.getByRole("button", { name: "Add account", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Account added");
  await expect(page).toHaveURL(/\/$/);
  await page
    .locator(".attention-row")
    .filter({ hasText: "Add the current account state" })
    .click();
  await step.getByLabel("Cash balance (CAD)", { exact: true }).fill("200");
  await step
    .getByLabel("Broker-reported total equity (CAD)", { exact: true })
    .fill("1200");
  await step.getByRole("button", { name: "Add holding", exact: true }).click();
  await step.getByLabel("Symbol 1", { exact: true }).fill("BTC-CAD");
  await step.getByLabel("Quantity 1", { exact: true }).fill("0.01");
  await step.getByLabel("Average cost 1", { exact: true }).fill("100000");
  await step
    .getByRole("checkbox", { name: /I checked working orders/ })
    .check();
  await step.getByRole("button", { name: "Save account snapshot" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Dated account snapshot saved",
  );
  const state = await (await page.request.get("/api/portfolio")).json();
  const crypto = state.accounts.find(
    (a: { account_name: string }) => a.account_name === "Crypto E2E",
  );
  expect(crypto.strategy_profile).toBe("CRYPTO");
  expect(Number(crypto.holdings[0].quantity)).toBe(0.01);
  expect(
    await (
      await page.request.get(
        "/api/transactions?account_id=" + crypto.account_id,
      )
    ).json(),
  ).toHaveLength(0);
  await page.getByRole("link", { name: "Watchlist", exact: true }).click();
  await expect(page).toHaveURL(/\/watchlist$/);
  await page.getByLabel("Watchlist symbol").fill("ETH-CAD");
  await page.getByRole("button", { name: "Add to watchlist" }).click();
  await expect(
    page.locator(".watch-row").filter({ hasText: "ETH-CAD" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "GPT-6.1 Sol", exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("Reasoning effort")).toHaveValue("high");
  await expect(page.getByLabel("Monthly research budget (USD)")).toHaveValue(
    "100",
  );
  await expect(page.locator(".budget-summary")).toContainText(
    "Weekday allowance:",
  );
  await page.getByText("Research source health", { exact: true }).click();
  await expect(page.getByLabel("Research source health")).toContainText(
    "No feed checks recorded yet",
  );
  const originalSettings = await (
    await page.request.get("/api/settings")
  ).json();
  const weekdayCycle = page.getByRole("checkbox", {
    name: "Run a cycle every weekday",
  });
  const scheduledResearch = page.getByRole("checkbox", {
    name: "Include AI research in scheduled cycles",
  });
  expect(await weekdayCycle.isChecked()).toBe(
    originalSettings.settings.daily_enabled,
  );
  expect(await scheduledResearch.isChecked()).toBe(
    originalSettings.settings.automatic_ai,
  );
  await expect(
    page.getByLabel("Maximum web research calls per cycle"),
  ).toHaveValue(String(originalSettings.settings.web_search_calls));
  await expect(page.getByRole("group", { name: "Weekday schedule" })).toContainText(
    "including exchange holidays",
  );
  const budget = await (await page.request.get("/api/system")).json();
  await page.getByLabel("Monthly research budget (USD)").fill("120");
  await expect(page.locator(".budget-summary")).toContainText(
    new Intl.NumberFormat("en-CA", {
      style: "currency",
      currency: "USD",
    }).format(120 / budget.usage.weekdays_in_month),
  );
  await weekdayCycle.check();
  await scheduledResearch.check();
  await page.getByRole("checkbox", { name: "Enforce the suggested daily allowance as a hard limit" }).uncheck();
  await page.getByLabel("Weekday cycle time (Eastern)").fill("18:15");
  await page.getByLabel("Maximum web research calls per cycle").fill("15");
  await page.getByRole("button", { name: "Save settings", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Settings saved");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const savedSettings = await (await page.request.get("/api/settings")).json();
  expect(savedSettings.settings).toMatchObject({
    daily_enabled: true,
    automatic_ai: true,
    enforce_daily_budget: false,
    post_market_hour: 18,
    post_market_minute: 15,
    web_search_calls: 15,
    monthly_budget: "120",
    per_job_budget: originalSettings.settings.per_job_budget,
    universe: originalSettings.settings.universe,
    core_symbols: originalSettings.settings.core_symbols,
  });
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await expect(weekdayCycle).toBeChecked();
  await expect(scheduledResearch).toBeChecked();
  await expect(page.getByLabel("Weekday cycle time (Eastern)")).toHaveValue("18:15");
  await weekdayCycle.uncheck();
  await scheduledResearch.uncheck();
  await page.getByRole("button", { name: "Save settings", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Settings saved");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const pausedSettings = await (await page.request.get("/api/settings")).json();
  expect(pausedSettings.settings.daily_enabled).toBe(false);
  expect(pausedSettings.settings.automatic_ai).toBe(false);
  expect(pausedSettings.settings.web_search_calls).toBe(15);
});

test("all account checks remain on Overview when the cycle scope changes", async ({
  page,
}) => {
  await page.goto("/");
  const state = await (await page.request.get("/api/portfolio")).json();
  const a = state.accounts[0];
  const old = await page.request.post("/api/reconciliations", {
    headers: { Origin: new URL(page.url()).origin },
    data: {
      account_id: a.account_id,
      as_of: new Date().toISOString(),
      reported_cash: a.cash,
      reported_equity: "10000",
      positions_match: false,
      orders_verified: true,
      note: "Controlled mismatch for UI check",
    },
  });
  expect(old.ok()).toBe(true);
  await page.request.post("/api/recommendations/revalidate", {
    data: {},
    headers: { Origin: new URL(page.url()).origin },
  });
  await page.reload();
  const step = page.getByRole("article", { name: "Current step" });
  await page
    .locator(".attention-row")
    .filter({ hasText: "Confirm your account figures" })
    .click();
  await expect(
    step.getByRole("heading", { name: "Confirm your account figures" }),
  ).toBeVisible();
  await page
    .getByLabel("Cycle account scope")
    .selectOption(state.accounts[1].account_id);
  await expect(
    step.getByRole("heading", { name: "Confirm your account figures" }),
  ).toBeVisible();
  await expect(
    page.getByText("Across all accounts", { exact: true }),
  ).toBeVisible();
  await step.getByRole("checkbox").check();
  await step.getByRole("button", { name: "Confirm these figures" }).click();
  await expect(page.getByRole("status")).toContainText(
    "Related action checks updated",
  );
  const updated = await (await page.request.get("/api/portfolio")).json();
  expect(updated.accounts[0].cash_verified).toBe(true);
  await expect(step).toHaveCount(0);
  // A refresh from another account's blocked ticket must review that ticket's account.
  const recommendations = await (
    await page.request.get("/api/recommendations")
  ).json();
  const blocked = {
    ...recommendations[0],
    status: "VALIDATING",
    remaining_quantity: null,
    expires_at: new Date(Date.now() + 3600000).toISOString(),
    validation: {
      ...recommendations[0].validation,
      eligible: false,
      blockers: ["Current market evidence required"],
    },
  };
  await page.route("**/api/recommendations", (route) =>
    route.fulfill({ json: [blocked] }),
  );
  let requestedAccount: string | null = null;
  await page.route("**/api/runs", (route) => {
    if (route.request().method() !== "POST") return route.continue();
    requestedAccount = route.request().postDataJSON().account_id;
    return route.fulfill({
      status: 422,
      json: { detail: "Controlled test: no model call" },
    });
  });
  await page.reload();
  await page
    .locator(".attention-row")
    .filter({ hasText: "Review buy CP.TO" })
    .click();
  await page
    .getByLabel("Cycle account scope")
    .selectOption(state.accounts[1].account_id);
  await step.getByRole("button", { name: "Run a fresh cycle" }).click();
  await expect(
    page
      .getByRole("alert")
      .filter({ hasText: "Controlled test: no model call" }),
  ).toBeVisible();
  expect(requestedAccount).toBe(a.account_id);
  await expect(page.getByLabel("Cycle account scope")).toHaveValue(
    a.account_id,
  );
});

test("compact responsive Overview, readable theme and no separate action pages", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: "Run cycle", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await expect(page.locator("#accounts")).toHaveCount(0);
  await expect(page.getByRole("article", { name: "Current step" })).toHaveCount(
    0,
  );
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await page.getByRole("link", { name: "Portfolio", exact: true }).click();
  await expect(page.locator("#accounts")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "test-results/mobile-overview.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/activity");
  await expect(page).toHaveURL(/\/history$/);
  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await page.screenshot({ path: "test-results/overview.png", fullPage: true });
});

test("a purchase total entered as an extra charge is obvious and needs a receipt check", async ({
  page,
}) => {
  await page.goto("/portfolio");
  await page
    .locator(".account-row")
    .filter({ hasText: "Investment account" })
    .getByRole("button", { name: "Record activity", exact: true })
    .click();
  const step = page.getByRole("article", { name: "Current step" });
  await step
    .getByLabel("Stock symbol or crypto pair", { exact: true })
    .fill("VFV.TO");
  await step
    .getByLabel("Number of shares you bought", { exact: true })
    .fill("11");
  await step
    .getByLabel("Price for one share (CAD)", { exact: true })
    .fill("182.84");
  const total = step.getByRole("region", { name: "Trade total" });
  await expect(total).toContainText("$2,011.24");
  await expect(
    step.getByRole("button", { name: "Save this purchase" }),
  ).toBeEnabled();
  await step
    .getByRole("checkbox", { name: "My broker charged an extra trading fee" })
    .check();
  await step
    .getByLabel("Extra trading charge (CAD)", { exact: true })
    .fill("2011.24");
  await expect(total).toContainText("$4,022.48");
  await expect(step.getByRole("alert")).toContainText("full purchase amount");
  await expect(
    step.getByRole("button", { name: "Save this purchase" }),
  ).toBeDisabled();
  await step.getByRole("checkbox", { name: /I checked my receipt/ }).check();
  await expect(
    step.getByRole("button", { name: "Save this purchase" }),
  ).toBeEnabled();
  await step
    .getByRole("checkbox", { name: "My broker charged an extra trading fee" })
    .uncheck();
  await expect(total).toContainText("$2,011.24");
  await expect(step.getByRole("alert")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "test-results/trade-entry-mobile.png",
    fullPage: true,
  });
  // This is a form verification only; no fictitious second trade is submitted.
});

test("a management review can be completed without creating an order or fill", async ({ page }) => {
  await page.goto("/");
  const headers={Origin:new URL(page.url()).origin};
  const accountResponse=await page.request.post("/api/accounts",{headers,data:{name:"Management workflow account",broker:"Controlled test",account_type:"TFSA",currency:"CAD",strategy_profile:"CORE_ACTIVE",fractional_shares:false}});
  expect(accountResponse.ok()).toBeTruthy();
  const account=await accountResponse.json();
  const statement=await page.request.post("/api/statements",{headers,data:{account_id:account.id,as_of:new Date().toISOString(),cash:"500",orders_verified:true,acknowledge_history_gap:true,source:"Controlled management workflow opening",positions:[{symbol:"CP.TO",quantity:"1",average_cost:"100"}]}});
  expect(statement.ok()).toBeTruthy();
  await page.reload();
  const item=page.locator(".attention-item").filter({hasText:"Management workflow account"}).filter({hasText:"Review CP.TO management"});
  await expect(item).toHaveCount(1);
  await item.locator(".attention-row").click();
  const step=page.getByRole("article",{name:"Current step"});
  await step.getByLabel("Management decision",{exact:true}).selectOption("RETAIN");
  await step.getByLabel("Purpose of holding this position").fill("Review the company thesis with explicit position limits");
  await step.getByLabel("Holding horizon").fill("Weeks, with a dated review of the thesis");
  await step.getByLabel("Next review (your local time)").fill(new Date(Date.now()+3*86400000).toISOString().slice(0,16));
  await step.getByLabel("Decision rationale").fill("Continue under explicit terms while reviewing the investment thesis.");
  await step.getByRole("checkbox").check();
  await step.getByRole("button",{name:"Save management terms"}).click();
  await expect(page.getByRole("status")).toContainText("Management terms saved");
  await expect(item).toHaveCount(0);
  const after=await(await page.request.get("/api/portfolio")).json();
  const current=after.accounts.find((a:{account_id:string})=>a.account_id===account.id);
  expect(Number(current.cash)).toBe(500); expect(Number(current.holdings[0].quantity)).toBe(1);
  expect(current.holdings[0].management_state.current_amendment.purpose).toContain("company thesis");
  const transactions=await(await page.request.get(`/api/transactions?account_id=${account.id}`)).json();
  expect(transactions).toHaveLength(0);
  const orders=await(await page.request.get("/api/orders")).json();
  expect(orders.orders.filter((o:{account_id:string})=>o.account_id===account.id)).toHaveLength(0);
  await page.reload(); await expect(item).toHaveCount(0);
});

test("market sources are clickable and scheduled failures remain visible", async ({page}) => {
  const id="s_1234567890abcdef";
  await page.route("**/api/runs",route=>route.fulfill({json:[{id:"controlled-review",created_at:new Date().toISOString(),model:"FIXTURE",reasoning_effort:"high",sources:[{source_id:id,source_url:"https://issuer.example/event"}],validity:{strategy_current:true,by_account:{test:new Date(Date.now()+86400000).toISOString()}},result:{summary:"Controlled current review",cash_plan:"Retain recorded cash",market_assessment:`A dated policy event [${id}]`,strategy_review:"No rule changes",next_review:"Next completed session",data_gaps:[],actions:[],watchlist_notes:[]}}]}));
  await page.route("**/api/jobs",route=>route.fulfill({json:[{id:"scheduled-failure",kind:"DAILY_ANALYSIS",status:"FAILED",created_at:new Date().toISOString(),params:{ai_requested:true},progress:"Stopped",error:"Controlled scheduled failure"}]}));
  await page.goto("/");
  await expect(page.locator(".cycle-failure")).toBeVisible();
  await page.locator(".cycle-failure summary").click();
  await expect(page.locator(".cycle-failure")).toContainText("Controlled scheduled failure");
  await page.getByRole("button",{name:"Full report",exact:true}).click();
  const report=page.locator(".cycle-report-body");
  await expect(report.locator('a[href="https://issuer.example/event"]')).toBeVisible();
  await expect(report).not.toContainText(id);
});
