import { WeekPick } from "@/components/nds/windows/finance/flow/WeekPick";
import React, { useState } from "react";
import { toast } from "sonner";
import { ArrowLeftRight } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const KINDS = [["transfer", "Move between buckets"], ["loan_repay", "Pay down Line of Credit"], ["advance", "Post resident advance"],
  ["withdraw", "Hand cash to resident"], ["pay_for", "Pay a bill for the resident"]];
const NAMES = { checking: "Cash in Hand", savings: "Savings", escrow: "Rent", program_fee: "PACT Fee", loan: "Line of Credit" };
const HOLD = ["checking", "savings", "escrow", "program_fee"];
const FROM = { transfer: HOLD, loan_repay: HOLD, withdraw: ["checking", "savings"], pay_for: [...HOLD, "loan"], advance: [] };
const ADVANCE_CATS = ["Work supplies", "Prescription co-pay", "Transportation", "Clothing", "Food", "Phone", "Other"];
const blank = { kind: "transfer", from_bucket: "checking", to_bucket: "savings", amount: "", note: "", payee: "", category: "", date: "", deposit_to: "petty" };

/** Staff with the Move money permission move a resident's money; bills paid for them also land in TEA's spending. */
export default function MoveMoney({ residentId, balances, onDone, startOpen = false, onCancel }) {
  const [open, setOpen] = useState(startOpen);
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const pick = (kind) => setF((x) => ({ ...x, kind, from_bucket: FROM[kind][0] || "", to_bucket: kind === "transfer" ? "savings" : "" }));
  const has = (b) => (b === "loan" ? Infinity : balances[b] || 0);
  const owed = Math.max(-(balances.loan || 0), 0);
  const amt = Number(f.amount) || 0;
  const warn = f.from_bucket && amt > has(f.from_bucket) + 0.005 ? `${NAMES[f.from_bucket]} only has ${money(has(f.from_bucket))}`
    : f.kind === "loan_repay" && amt > owed + 0.005 ? `More than the ${money(owed)} owed`
      : f.kind === "transfer" && f.from_bucket === f.to_bucket ? "Pick a different bucket" : "";
  const ok = amt > 0 && f.note.trim() && !warn && (f.kind !== "pay_for" || f.payee.trim()) && (f.kind !== "advance" || f.category);
  const send = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      await finApi.post(`/moves/${residentId}`, { ...f, amount: amt, from_bucket: f.from_bucket || null, to_bucket: f.to_bucket || null, date: f.date || null, for_week: f.for_week || null, deposit_to: f.kind === "loan_repay" && f.from_bucket === "checking" ? f.deposit_to : null });
      toast.success(`${KINDS.find(([k]) => k === f.kind)[1]} · ${money(amt)} done`); setF(blank); setOpen(false); onDone?.();
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  if (!open) return (
    <button type="button" onClick={() => setOpen(true)} data-testid="move-money-open" className={`${btnGold} inline-flex items-center gap-1.5`}>
      <ArrowLeftRight className="h-3.5 w-3.5" /> Move money</button>);
  const L = (label, el) => <label className="space-y-1 block"><span className="nds-label-dim text-[9px]">{label}</span>{el}</label>;
  const sel = (k, opts, id) => <select value={f[k]} onChange={set(k)} data-testid={id} className={`${field} w-full`}>
    {opts.map((b) => <option key={b} value={b}>{NAMES[b]}{b !== "loan" ? ` · ${money(balances[b] || 0)}` : ` · ${money(owed)} owed`}</option>)}</select>;
  return (
    <form onSubmit={send} className="p-4 border border-nex-gold/40 rounded-sm space-y-3" data-testid="move-money-form">
      <div className="font-serif text-nex-silver">Move money</div>
      <div className="flex flex-wrap gap-2">
        {KINDS.map(([k, l]) => <button type="button" key={k} onClick={() => pick(k)} data-testid={`move-money-kind-${k}`}
          className={`px-3 py-1 rounded-full border font-mono text-[10px] uppercase tracking-[0.14em] transition-colors ${f.kind === k ? "border-nex-gold text-nex-gold" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>{l}</button>)}
      </div>
      <div className="grid grid-cols-2 gap-2">
        {FROM[f.kind].length > 0 && L("From", sel("from_bucket", FROM[f.kind], "move-money-from"))}
        {f.kind === "transfer" && L("To", sel("to_bucket", HOLD, "move-money-to"))}
        {f.kind === "loan_repay" && f.from_bucket === "checking" && L("Deposit into", <select value={f.deposit_to} onChange={set("deposit_to")} data-testid="move-money-deposit-to" className={`${field} w-full`}>
          <option value="petty">Petty Cash</option><option value="bank">Bank · TEA-First Reliance …1403</option></select>)}
        {L("Amount $", <input type="number" min="0.01" step="0.01" required value={f.amount} onChange={set("amount")} data-testid="move-money-amount" className={`${field} w-full`} />)}
        {L("Counts in week ending", <WeekPick value={f.for_week || ""} onChange={set("for_week")} testid="move-money-for-week" />)}
        {f.kind === "advance" && L("Item category", <select value={f.category} onChange={set("category")} required data-testid="move-money-advance-category" className={`${field} w-full`}>
          <option value="">Pick one…</option>{ADVANCE_CATS.map((c) => <option key={c} value={c}>{c}</option>)}</select>)}
        {f.kind === "pay_for" && <>
          {L("Paid to", <input value={f.payee} onChange={set("payee")} placeholder="e.g. T-Mobile" data-testid="move-money-payee" className={`${field} w-full`} />)}
          {L("What for", <input value={f.category} onChange={set("category")} placeholder="e.g. Phone bill" data-testid="move-money-category" className={`${field} w-full`} />)}
          {L("Date paid", <input type="date" value={f.date} onChange={set("date")} data-testid="move-money-date" className={`${field} w-full`} />)}
        </>}
      </div>
      {f.kind === "advance" && <p className="text-[11px] text-nex-muted" data-testid="move-money-advance-hint">Adds the exact amount to their Line of Credit right away, under your staff ID. Go over it with them at the weekly sit-down and agree on the repayment plan.</p>}
      {L(f.kind === "advance" ? "Receipt / note (required)" : "Reason (required)", <input value={f.note} onChange={set("note")} required data-testid="move-money-note" className={`${field} w-full`} />)}
      {f.kind === "loan_repay" && f.from_bucket !== "checking" && <p className="text-[11px] text-nex-muted" data-testid="move-money-ledger-only">{NAMES[f.from_bucket]} is already held in TEA's accounts — this only moves it on the resident's ledger. No Petty Cash or bank entry.</p>}
      {f.kind === "pay_for" && <p className="text-[11px] text-nex-muted">Also recorded in TEA's program spending, so it doesn't need to be entered again.</p>}
      {warn && <p data-testid="move-money-warn" className="text-[11px] text-yellow-300">{warn}</p>}
      <div className="flex justify-end gap-3">
        <button type="button" onClick={() => { setOpen(false); onCancel?.(); }} data-testid="move-money-cancel" className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
        <button type="submit" disabled={busy || !ok} data-testid="move-money-submit" className={btnGold}>{busy ? "Saving…" : "Save move"}</button>
      </div>
    </form>
  );
}
