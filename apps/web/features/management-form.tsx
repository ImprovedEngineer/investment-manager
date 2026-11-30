"use client";
import { useState } from "react";
import type { Account, Holding } from "@/types";
import { Field } from "@/components/form-fields";
import { formValues, stamp, unitPrice } from "@/lib/api";
import type { Mutation } from "./work-items";

export function ManagementForm({ account, holding, busy, mutate, done }: {
  account: Account; holding: Holding; busy: boolean; mutate: Mutation; done: () => void;
}) {
  const state = holding.management_state;
  const current = state?.current_amendment;
  const [decision, setDecision] = useState("");
  const [exitPolicy, setExitPolicy] = useState<string>(current?.exit_policy || "REVIEW");
  const [stopBasis, setStopBasis] = useState<string>(current?.stop_basis || "NONE");
  const [reviewId] = useState(state?.review_id);
  const stale = state?.review_id !== reviewId;
  const canFollowFrozen = Boolean(state?.plan_id && (
    (state.frozen_stop != null && ["PRICE", "COMPLETED_CLOSE"].includes(state.frozen_stop_basis || "")) ||
    (state.frozen_target_is_exit && state.frozen_target != null)
  ) && !(state.frozen_target_is_exit && state.frozen_target == null));
  if (!state?.review_id)
    return <p role="alert">Refresh the account to load the current management terms before saving.</p>;
  return (
    <form className="form" onSubmit={async (event) => {
      event.preventDefault();
      if (stale) return;
      const values = formValues(event.currentTarget);
      const retaining = decision === "RETAIN";
      if (await mutate(`positions/${encodeURIComponent(holding.symbol)}/management`, {
        account_id: account.account_id, expected_review_id: reviewId,
        decision, purpose: values.purpose, horizon: values.horizon,
        stop: retaining && stopBasis !== "NONE" ? values.stop : null,
        stop_basis: retaining ? stopBasis : "NONE",
        exit_policy: retaining ? exitPolicy : "FOLLOW_FROZEN",
        target: retaining && values.target ? values.target : null,
        review_at: new Date(values.review_at).toISOString(), reason: values.reason,
        acknowledge_policy_exception: values.acknowledge === "on",
      }, "Management terms saved. Broker orders and fills remain separate.")) done();
    }}>
      <p>Choose how to manage <strong>{holding.symbol}</strong> in {account.account_name}, and set its next review.</p>
      {stale && <p role="alert">Management changed while this form was open. Close and reopen this review before saving.</p>}
      <p className="muted">
        Recorded stop: {unitPrice(state.stop, holding.currency)} ({state.stop_trigger_basis.toLowerCase().replaceAll("_", " ")}).
        {" "}{state.target_is_exit ? "Fixed exit" : "Review level"}: {unitPrice(state.target, holding.currency)}.
      </p>
      {state.reasons?.map((reason) => <p key={reason}>{reason}</p>)}
      {current && <details><summary>Current dated management decision</summary>
        <p>{current.purpose}. {current.horizon}. Next review {stamp(current.review_at)}.</p><p>{current.reason}</p>
      </details>}
      <Field label="Management decision">
        <select name="decision" required value={decision} onChange={(e) => setDecision(e.target.value)}>
          <option value="" disabled>Choose a decision</option>
          <option value="RETAIN">Retain under dated management terms</option>
          <option value="EXIT_REVIEW">Review a possible exit now</option>
          {canFollowFrozen && <option value="FOLLOW_FROZEN">Follow the original entry plan</option>}
        </select>
      </Field>
      <Field label="Purpose of holding this position"><input name="purpose" minLength={5} maxLength={500} required defaultValue={current?.purpose || ""} /></Field>
      <Field label="Holding horizon"><input name="horizon" minLength={3} maxLength={500} required defaultValue={current?.horizon || ""} placeholder="The period and conditions you intend to review" /></Field>
      {decision === "RETAIN" && <>
        <Field label="Stop trigger basis"><select name="stop_basis" value={stopBasis} onChange={(e) => setStopBasis(e.target.value)}>
          <option value="NONE">No mechanical stop; retain the risk exception</option>
          <option value="COMPLETED_CLOSE">Completed daily close</option>
          <option value="PRICE">Observed market price</option>
        </select></Field>
        {stopBasis !== "NONE" && <Field label={`Management stop (${holding.currency})`}><input name="stop" type="number" step="0.00000001" min="0.00000001" defaultValue={current?.stop ?? ""} required /></Field>}
        <Field label="Profit / exit management"><select name="exit_policy" value={exitPolicy} onChange={(e) => setExitPolicy(e.target.value)}>
          <option value="REVIEW">Review the thesis; target is informational</option>
          <option value="FIXED_TARGET">Binding fixed-target exit commitment</option>
          {state.plan_id && <option value="FOLLOW_FROZEN">Keep the original exit terms</option>}
        </select></Field>
        {exitPolicy !== "FOLLOW_FROZEN" && <Field label={`${exitPolicy === "FIXED_TARGET" ? "Fixed exit target" : "Optional review level"} (${holding.currency})`}>
          <input name="target" type="number" step="0.00000001" min="0.00000001" defaultValue={current?.target ?? ""} required={exitPolicy === "FIXED_TARGET"} />
        </Field>}
      </>}
      <Field label="Next review (your local time)"><input name="review_at" type="datetime-local" required /></Field>
      <Field label="Decision rationale"><textarea name="reason" required minLength={10} maxLength={2000} rows={3} /></Field>
      <label className="checkbox"><input name="acknowledge" type="checkbox" required />
        I approve these terms, including any change to the original stop or fixed exit. I understand that actual broker protection and trades must be recorded separately.
      </label>
      <button disabled={busy || !decision || stale}>Save management terms</button>
      <small>This saves a dated decision. An exit review remains an open task until a further decision; no order or fill is inferred.</small>
    </form>
  );
}
