import { z } from "zod";
export function requestId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(
    "",
  );
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok)
    throw new Error(
      typeof result.detail === "string"
        ? result.detail
        : JSON.stringify(result.detail),
    );
  return result;
}
export const money = (
  value: string | number | null | undefined,
  currency = "CAD",
  maximumFractionDigits = 2,
) =>
  value === null || value === undefined
    ? "Unavailable"
    : new Intl.NumberFormat("en-CA", {
        style: "currency",
        currency,
        maximumFractionDigits,
      }).format(Number(value));
export const unitPrice = (
  value: string | number | null | undefined,
  currency = "CAD",
) =>
  money(value, currency, value != null && Math.abs(Number(value)) < 1 ? 8 : 2);
export const percent = (value: string | number | null | undefined) =>
  value === null || value === undefined
    ? "Unavailable"
    : new Intl.NumberFormat("en-CA", {
        style: "percent",
        maximumFractionDigits: 2,
      }).format(Number(value));
export const stamp = (value: string | null | undefined) =>
  value
    ? new Intl.DateTimeFormat("en-CA", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "America/New_York",
      }).format(new Date(value)) + " ET"
    : "Not recorded";
export const decimal = z
  .string()
  .regex(/^\d+(\.\d{1,8})?$/, "Use a positive decimal with up to 8 places");
export const positiveDecimal = decimal.refine(
  (v) => Number(v) > 0,
  "Must be greater than zero",
);
export function formValues(form: HTMLFormElement) {
  return Object.fromEntries(new FormData(form).entries()) as Record<
    string,
    string
  >;
}
export const localDate = (seconds = false) => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, seconds ? 19 : 16);
};
