import { describe, it, expect } from "vitest";
import { money, unitPrice, requestId, decimal } from "../../lib/api";
describe("financial display and precision", () => {
  it("preserves unavailable amounts and distinct currencies", () => {
    expect(money(null)).toBe("Unavailable");
    expect(money(0)).toContain("0.00");
    expect(money(100, "USD")).not.toBe(money(100, "CAD"));
  });
  it("permits eight-place crypto precision and rejects silent extra decimals", () => {
    expect(decimal.safeParse("0.00000001").success).toBe(true);
    expect(decimal.safeParse("0.000000001").success).toBe(false);
  });
  it("uses independent request ids", () => {
    expect(requestId()).not.toBe(requestId());
  });
  it("shows sub-cent crypto unit prices without rounding them to zero", () => {
    expect(unitPrice("0.00003734")).toContain("0.00003734");
    expect(unitPrice("0.7462")).toContain("0.7462");
    expect(unitPrice(null)).toBe("Unavailable");
    expect(money("12.345678")).toContain("12.35");
  });
});
