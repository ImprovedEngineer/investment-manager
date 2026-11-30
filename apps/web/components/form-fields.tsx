"use client";
import { useId, cloneElement, type ReactElement, type ReactNode } from "react";
export type FormProps = {
  mutate: (path: string, body: unknown, message?: string) => Promise<unknown>;
  busy: boolean;
  done: () => void;
};
export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  const id = useId();
  const hintId = hint ? id + "-hint" : undefined;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {cloneElement(
        children as ReactElement<{ id?: string; "aria-describedby"?: string }>,
        { id, "aria-describedby": hintId },
      )}
      {hint && (
        <small id={hintId} className="field-hint">
          {hint}
        </small>
      )}
    </div>
  );
}
export function FormActions({
  busy,
  disabled = false,
  label = "Save",
}: {
  busy: boolean;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <div className="dialog-actions">
      <button disabled={busy || disabled} type="submit">
        {busy ? "Saving..." : label}
      </button>
    </div>
  );
}
