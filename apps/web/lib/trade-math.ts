const SCALE = 100000000n;
function decimal8(value: string): bigint | null {
  const match = /^(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(
    value.startsWith(".") ? "0" + value : value,
  );
  if (!match) return null;
  let digits = (match[1] + (match[2] || "")).replace(/^0+/, "") || "0";
  if (digits === "0") return 0n;
  const exponent = Number(match[3] || 0);
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 100) return null;
  let shift = 8 + exponent - (match[2]?.length || 0);
  if (shift < 0) {
    const removed = -shift;
    if (removed > digits.length || !digits.endsWith("0".repeat(removed)))
      return null;
    digits = digits.slice(0, -removed) || "0";
    shift = 0;
  }
  if (digits.length + shift > 24) return null;
  return BigInt(digits) * 10n ** BigInt(shift);
}
function decimalString(value: bigint, places: number): string {
  const sign = value < 0n ? "-" : "";
  const digits = (value < 0n ? -value : value)
    .toString()
    .padStart(places + 1, "0");
  const fraction = digits.slice(-places).replace(/0+$/, "");
  return sign + digits.slice(0, -places) + (fraction ? "." + fraction : "");
}
export type TradeSummary = {
  quoteSubtotal: string;
  accountSubtotal: string;
  charge: string;
  total: string;
  cashChange: string;
  direction: "in" | "out";
  largeCharge: boolean;
};
export function calculateTrade(
  kind: "BUY" | "SELL",
  quantity: string,
  price: string,
  charge = "0",
  fx = "1",
): TradeSummary | null {
  const q = decimal8(quantity),
    p = decimal8(price),
    fee = decimal8(charge),
    rate = decimal8(fx);
  if (
    q === null ||
    p === null ||
    fee === null ||
    rate === null ||
    q <= 0n ||
    p <= 0n ||
    rate <= 0n
  )
    return null;
  // Match the ledger: exchange-converted unit price rounded to eight decimals,
  // then exact quantity multiplication. Keep decimal strings out of float math.
  const accountPrice = (p * rate + SCALE / 2n) / SCALE;
  if (accountPrice <= 0n) return null;
  const gross = q * accountPrice;
  const fee16 = fee * SCALE;
  const net = kind === "BUY" ? -(gross + fee16) : gross - fee16;
  return {
    quoteSubtotal: decimalString(q * p, 16),
    accountSubtotal: decimalString(gross, 16),
    charge: decimalString(fee, 8),
    total: decimalString(net < 0n ? -net : net, 16),
    cashChange: decimalString(net, 16),
    direction: net < 0n ? "out" : "in",
    largeCharge: fee > 0n && fee16 >= gross,
  };
}
