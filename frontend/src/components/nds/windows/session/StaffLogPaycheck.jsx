import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Banknote } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";
import { SPLIT_KEYS } from "@/components/nds/windows/finance/PaycheckForm";

const LBL = Object.fromEntries(SPLIT_KEYS);
// Payment order: Case Management → Rent → Line of Credit → Cash in Hand (savings / tithe only if staff choose).
const KEYS = [["case_management", LBL.case_management], ["rent", LBL.rent], ["loan", "Line of Credit payback"], ["savings", LBL.savings], ["checking", LBL.checking], ["tithe", LBL.tithe]];
const r2 = (v) => Math.round(v * 100) / 100;
export const allocate = (gross, need) => {
  let left = r2(Number(gross) || 0);
  const out = { tithe: "", savings: "" };
  for (const k of ["case_management", "rent", "loan"]) { const x = r2(Math.min(left, need[k] || 0)); out[k] = x ? String(x) : ""; left = r2(left - x); }
  out.checking = left ? String(left) : "";
  return out;
};
export const orderBreaks = (split, need) => {
  const n = (k) => Number(split[k]) || 0;
  const cmShort = n("case_management") < (need.case_management || 0) - 0.005;
  const rentShort = n("rent") < (need.rent || 0) - 0.005;
  const out = [];
  if (n("rent") > 0.005 && cmShort) out.push("Rent is getting money while Case Management is still due");
  if (n("checking") + n("savings") + n("tithe") > 0.005 && (cmShort || rentShort)) out.push(`Cash / Savings are getting money while ${cmShort ? "Case Management" : "Rent"}${cmShort && rentShort ? " and Rent" : ""} still ${cmShort && rentShort ? "have" : "has"} a deficit`);
  return out;
};
const blank = () => ({ pay_period_start: "", pay_period_end: "", pay_date: "", hours: "", note: "", employer: "", gross_amount: "", split: Object.fromEntries(KEYS.map(([k]) => [k, ""])) });

/** Staff fill the same paycheck screen the resident uses, with the resident beside them. Counts right away (verified). */
export default function StaffLogPaycheck({ residentId, onDone, backfill = false, label = "Log paycheck with the resident", where = "in a sit-down session", startOpen = false, onCancel }) {
  const [open, setOpen] = useState(startOpen);
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [owed, setOwed] = useState(0);
  const [need, setNeed] = useState(null);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (!open) return;
    finApi.get(`/residents/${residentId}/balances`).then((b) => setOwed(Math.max(-(b?.balances?.loan || 0), 0))).catch(() => {});
    finApi.get(`/waterfall/${residentId}`).then((w) => setNeed(w.needs)).catch(() => {});
  }, [open, residentId]);
  const capped = need && { ...need, loan: Math.min(need.loan, owed) };
  const setGross = (v) => setF((x) => ({ ...x, gross_amount: v, split: !touched && capped ? allocate(v, capped) : x.split }));
  const warn = need ? orderBreaks(f.split, need) : [];
  const placed = Object.values(f.split).reduce((a, v) => a + (Number(v) || 0), 0);
  const left = Math.round(((Number(f.gross_amount) || 0) - placed) * 100) / 100;
  const send = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      const split = Object.fromEntries(Object.entries(f.split).map(([k, v]) => [k, Number(v) || 0]));
      const { note, hours, ...rest } = f;
      const base = backfill ? "Missing old-portal paycheck added while reconciling" : `Logged by staff ${where}`;
      const pc = await finApi.post("/paychecks", { ...rest, hours: hours === "" ? null : Number(hours), resident_id: residentId, gross_amount: Number(f.gross_amount), split, notes: note.trim() ? `${base} · ${note.trim()}` : base, legacy_backfill: backfill });
      await finApi.patch(`/paychecks/${pc.id}/verify`);
      toast.success(`Paycheck ${money(pc.gross_amount)} logged and posted to the ledger`); setF(blank()); setTouched(false); setOpen(false); onDone?.();
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  if (!open) return (
    <button type="button" onClick={() => setOpen(true)} data-testid="ss-log-paycheck-open" className={`${btnGold} inline-flex items-center gap-1.5`}>
      <Banknote className="h-3.5 w-3.5" /> {label}</button>);
  const L = (label, el) => <label className="space-y-1 block"><span className="nds-label-dim text-[9px]">{label}</span>{el}</label>;
  return (
    <form onSubmit={send} className="p-4 border border-nex-gold/40 rounded-sm space-y-3" data-testid="ss-log-paycheck-form">
      <div className="font-serif text-nex-silver">Log paycheck</div>
      <div className="grid grid-cols-2 gap-2">
        {L("Period start", <input type="date" required value={f.pay_period_start} onChange={(e) => setF({ ...f, pay_period_start: e.target.value })} data-testid="ss-pc-start" className={`${field} w-full`} />)}
        {L("Period end", <input type="date" required value={f.pay_period_end} onChange={(e) => setF({ ...f, pay_period_end: e.target.value })} data-testid="ss-pc-end" className={`${field} w-full`} />)}
        {L("Pay date", <input type="date" value={f.pay_date} onChange={(e) => setF({ ...f, pay_date: e.target.value })} data-testid="ss-pc-pay-date" className={`${field} w-full`} />)}
        {L("Hours worked", <input type="number" min="0" step="0.25" value={f.hours} onChange={(e) => setF({ ...f, hours: e.target.value })} data-testid="ss-pc-hours" className={`${field} w-full`} />)}
        {L("Employer", <input value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value })} data-testid="ss-pc-employer" className={`${field} w-full`} />)}
        {L("Total take-home $", <input type="number" min="0.01" step="0.01" required value={f.gross_amount} onChange={(e) => setGross(e.target.value)} data-testid="ss-pc-gross" className={`${field} w-full`} />)}
      </div>
      {L("Note", <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder="Optional" data-testid="ss-pc-note" className={`${field} w-full`} />)}
      <div className="space-y-2 p-3 border border-white/10 rounded-sm">
        <div className="flex justify-between text-sm"><span className="text-nex-silver">Where every dollar goes</span>
          <span data-testid="ss-pc-left" className={!(Number(f.gross_amount) > 0) ? "text-nex-muted" : left === 0 ? "text-emerald-300" : "text-yellow-300"}>{!(Number(f.gross_amount) > 0) ? "Enter the take-home first" : left === 0 ? "All placed" : left > 0 ? `${money(left)} left to place` : `${money(-left)} over — take some back`}</span></div>
        {need && <div data-testid="ss-pc-waterfall" className="text-[11px] text-nex-muted flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>Payment order · due now:</span>
          <span data-testid="ss-pc-need-cm">1. Case Management {money(need.case_management)}</span>
          <span data-testid="ss-pc-need-rent">2. Rent {money(need.rent)}</span>
          <span data-testid="ss-pc-need-loc">3. Line of Credit {money(capped.loan)}</span>
          <span>4. Cash in Hand gets the rest</span>
          <button type="button" onClick={() => { setTouched(false); setF((x) => ({ ...x, split: allocate(x.gross_amount, capped) })); }} data-testid="ss-pc-apply-waterfall" className="font-mono text-[10px] uppercase tracking-[0.14em] text-nex-gold hover:underline">Apply payment order</button>
        </div>}
        {KEYS.map(([k, label]) => (
          <label key={k} className="flex items-center gap-3 text-sm"><span className="flex-1 text-nex-silver">{label}{k === "loan" && <span data-testid="ss-pc-loan-owed" className="ml-2 font-mono text-[10px] text-nex-muted">{money(owed)} owed</span>}{k === "loan" && (Number(f.split.loan) || 0) > owed + 0.005 && <span data-testid="ss-pc-loan-over" className="ml-2 font-mono text-[10px] text-yellow-300">More than the {money(owed)} owed</span>}</span>
            <input type="number" min="0" step="0.01" placeholder="0.00" value={f.split[k]} onChange={(e) => { setTouched(true); setF({ ...f, split: { ...f.split, [k]: e.target.value } }); }} data-testid={`ss-pc-split-${k}`} className={`${field} w-32 text-right`} /></label>))}
        {left > 0 && <button type="button" onClick={() => setF({ ...f, split: { ...f.split, checking: String(Math.round(((Number(f.split.checking) || 0) + left) * 100) / 100) } })} data-testid="ss-pc-rest-checking" className="font-mono text-[10px] uppercase tracking-[0.14em] text-nex-gold">Put the rest in Cash in Hand</button>}
        {warn.map((w) => <p key={w} data-testid="ss-pc-waterfall-warn" className="text-[11px] text-yellow-300">{w} · this will show in the Problems Inbox</p>)}
      </div>
      <div className="flex justify-end gap-3">
        <button type="button" onClick={() => { setOpen(false); onCancel?.(); }} data-testid="ss-pc-cancel" className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
        <button type="submit" disabled={busy || !(Number(f.gross_amount) > 0) || left !== 0 || (Number(f.split.loan) || 0) > owed + 0.005} data-testid="ss-pc-submit" className={btnGold}>{busy ? "Logging…" : "Log paycheck"}</button>
      </div>
    </form>
  );
}
