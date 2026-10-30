import React, { useState } from "react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

export const SPLIT_KEYS = [
  ["tithe", "Tithe", "Recorded only"], ["rent", "Rent", "→ Rent"], ["case_management", "Case management", "→ Case Management"],
  ["savings", "Savings", "→ Savings"], ["checking", "Cash in Hand", "Kept by resident"],
];
const today = () => new Date().toISOString().slice(0, 10);
const blank = () => ({ pay_period_start: today(), pay_period_end: today(), employer: "", source: "employer_paycheck", gross_amount: "", notes: "",
  split: { tithe: "", rent: "", case_management: "", savings: "", checking: "" } });

export default function PaycheckForm({ residentId, onDone, onCancel }) {
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const setSplit = (k) => (e) => setF((x) => ({ ...x, split: { ...x.split, [k]: e.target.value } }));
  const total = Object.values(f.split).reduce((a, v) => a + (Number(v) || 0), 0);
  const remaining = Math.round(((Number(f.gross_amount) || 0) - total) * 100) / 100;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const pc = await finApi.post("/paychecks", { ...f, resident_id: residentId, gross_amount: Number(f.gross_amount),
        split: Object.fromEntries(Object.entries(f.split).map(([k, v]) => [k, Number(v) || 0])) });
      toast.success("Paycheck submitted for verification");
      if (pc.notice) toast.info(pc.notice, { id: "pc-invoice-pending" });
      onDone();
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };

  return (
    <form onSubmit={submit} data-testid="fin-paycheck-form" className="p-4 border border-nex-gold/30 rounded-sm space-y-3 bg-white/[0.02]">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Period start</span>
          <input type="date" required value={f.pay_period_start} onChange={set("pay_period_start")} data-testid="fin-paycheck-form-start" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Period end</span>
          <input type="date" required value={f.pay_period_end} onChange={set("pay_period_end")} data-testid="fin-paycheck-form-end" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Source</span>
          <select value={f.source} onChange={set("source")} data-testid="fin-paycheck-form-source" className={`${field} w-full`}>
            <option value="employer_paycheck">Employer paycheck</option><option value="outside_income">Outside income</option>
          </select></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Gross amount</span>
          <input type="number" min="0.01" step="0.01" required value={f.gross_amount} onChange={set("gross_amount")} data-testid="fin-paycheck-form-gross" className={`${field} w-full`} /></label>
      </div>
      <input value={f.employer} onChange={set("employer")} placeholder="Employer" data-testid="fin-paycheck-form-employer" className={`${field} w-full`} />
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
        {SPLIT_KEYS.map(([k, label, hint]) => (
          <label key={k} className="space-y-1"><span className="nds-label-dim text-[9px]">{label}</span>
            <input type="number" min="0" step="0.01" value={f.split[k]} onChange={setSplit(k)} data-testid={`fin-paycheck-form-split-${k}`} className={`${field} w-full`} />
            <span className="block font-mono text-[9px] text-nex-muted">{hint}</span></label>
        ))}
      </div>
      <input value={f.notes} onChange={set("notes")} placeholder="Notes (optional)" data-testid="fin-paycheck-form-notes" className={`${field} w-full`} />
      <div className="flex items-center gap-2">
        <span data-testid="fin-paycheck-form-remaining" className={`font-mono text-[11px] ${remaining === 0 && f.gross_amount ? "text-emerald-300" : "text-yellow-300"}`}>
          {!f.gross_amount ? "Enter the gross amount" : remaining === 0 ? "Split balanced" : `${money(remaining)} left to split`}
        </span>
        <button type="button" onClick={onCancel} data-testid="fin-paycheck-form-cancel" className="ml-auto font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted hover:text-nex-silver">Cancel</button>
        <button type="submit" disabled={busy || remaining !== 0 || !f.gross_amount} data-testid="fin-paycheck-form-submit" className={btnGold}>Submit paycheck</button>
      </div>
    </form>
  );
}
