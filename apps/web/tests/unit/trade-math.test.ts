import { describe, it, expect } from "vitest";
import { calculateTrade } from "../../lib/trade-math";
describe("trade totals shown before saving", () => {
  it("separates the share purchase from the extra charge", () => {
    const trade = calculateTrade("BUY", "11", "182.84");
    expect(trade?.accountSubtotal).toBe("2011.24");
    expect(trade?.total).toBe("2011.24");
    expect(trade?.charge).toBe("0");
    expect(trade?.cashChange).toBe("-2011.24");
    expect(trade?.largeCharge).toBe(false);
    const mistake = calculateTrade("BUY", "11", "182.84", "2011.24");
    expect(mistake?.total).toBe("4022.48");
    expect(mistake?.largeCharge).toBe(true);
  });
  it("subtracts a separate commission from a sale", () => {
    expect(calculateTrade("SELL", "11", "182.84", "1.25")?.total).toBe(
      "2009.99",
    );
    expect(calculateTrade("SELL", "11", "182.84", "1.25")?.direction).toBe(
      "in",
    );
  });
  it("preserves fractional coins, sub-cent prices and serialized zero charges", () => {
    expect(
      calculateTrade("BUY", "535592.103764", "0.00003734", "0E-8")?.total,
    ).toBe("19.99900915454776");
    expect(calculateTrade("BUY", ".5", "1E-8")?.total).toBe("0.000000005");
  });
  it("matches the ledger rounding of a foreign price before quantity multiplication", () => {
    expect(calculateTrade("BUY", "2", "100", "1", "1.4")?.total).toBe("281");
    expect(
      calculateTrade("BUY", "3", "0.12345678", "0", "1.23456789")
        ?.accountSubtotal,
    ).toBe("0.45724734");
  });
  it("waits for usable numbers rather than assuming missing prices or FX", () => {
    expect(calculateTrade("BUY", "11", "")).toBeNull();
    expect(calculateTrade("BUY", "11", "100", "0", "")).toBeNull();
    expect(calculateTrade("BUY", "0", "100")).toBeNull();
    expect(calculateTrade("BUY", "1", "0.000000001")).toBeNull();
  });
});
