import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Banknote } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";
import { SPLIT_KEYS } from "@/components/nds/windows/finance/PaycheckForm";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { OrderWarning, letters } from "./OrderWarning";
import { NoCashToggle } from "@/components/nds/windows/finance/NoCashToggle";
import { useFloatingWindows } from "@/lib/floatingWindows";

const LBL = Object.fromEntries(SPLIT_KEYS);
// Payment order: PACT Fee → Rent → Line of Credit → Cash in Hand (savings / tithe only if staff choose).
const KEYS = [["case_management", LBL.case_management], ["rent", LBL.rent], ["loan", "Line of Credit payback"], ["savings", LBL.savings], ["checking", LBL.checking], ["tithe", LBL.tithe]];
const r2 = (v) => Math.round(v * 100) / 100;
// Prorated Safety Floor: if gross − (Rent + CM due) leaves under 30%, Rent and CM take 35% each and the resident keeps the rest.
export const floorSplit = (gross, cmNeed = 125, rentNeed = 175) => {
  const g = r2(Math.max(Number(gross) || 0, 0));
  if (g > 0 && g - (cmNeed + rentNeed) < 0.3 * g - 0.005) {
    const full = cmNeed + rentNeed >= 0.7 * g - 0.005;
    const cm = r2(full ? g * 0.35 : Math.min(cmNeed, g * 0.35)), rent = r2(full ? g * 0.35 : Math.min(rentNeed, g * 0.35));
    return { rule: "safety_floor", case_management: cm, rent, net: r2(g - cm - rent) };
  }
  return null;
};
export const allocate = (gross, need) => {
  const fl = need.floor ? floorSplit(gross, need.case_management || 0, need.rent || 0) : null;
  if (fl) return { tithe: "", savings: "", loan: "", case_management: fl.case_management ? String(fl.case_management) : "", rent: fl.rent ? String(fl.rent) : "", checking: fl.net ? String(fl.net) : "" };
  let left = r2(Number(gross) || 0);
  const out = { tithe: "", savings: "" };
  for (const k of ["case_management", "rent", "loan"]) { const x = r2(Math.min(left, need[k] || 0)); out[k] = x ? String(x) : ""; left = r2(left - x); }
  out.checking = left ? String(left) : "";
  return out;
};
export const orderBreaks = (split, need) => {
  const n = (k) => Number(split[k]) || 0;
  const fl = need.floor ? floorSplit(Object.keys(split).reduce((a, k) => a + n(k), 0), need.case_management || 0, need.rent || 0) : null;
  if (fl && n("case_management") >= fl.case_management - 0.005 && n("rent") >= fl.rent - 0.005) return [];
  const cmShort = n("case_management") < (need.case_management || 0) - 0.005;
  const rentShort = n("rent") < (need.rent || 0) - 0.005;
  const out = [];
  const due = `${cmShort ? `PACT Fee (${money((need.case_management || 0) - n("case_management"))} short)` : ""}${cmShort && rentShort ? " and " : ""}${rentShort ? `Rent (${money((need.rent || 0) - n("rent"))} short)` : ""}`;
  if (n("rent") > 0.005 && cmShort) out.push(`Rent got ${money(n("rent"))} while PACT Fee was ${money((need.case_management || 0) - n("case_management"))} short`);
  if (n("loan") > 0.005 && (cmShort || rentShort)) out.push(`Line of Credit got ${money(n("loan"))} while ${due} still had a deficit`);
  if (n("checking") + n("savings") + n("tithe") > 0.005 && (cmShort || rentShort)) out.push(`Cash / Savings got ${money(n("checking") + n("savings") + n("tithe"))} while ${due} still had a deficit`);
  return out;
};
const blank = () => ({ pay_period_start: "", pay_period_end: "", pay_date: "", hours: "", note: "", employer: "", gross_amount: "", split: Object.fromEntries(KEYS.map(([k]) => [k, ""])) });

/** Staff fill the same paycheck screen the resident uses, with the resident beside them. Counts right away (verified). */
export default function StaffLogPaycheck({ residentId, onDone, backfill = false, label = "Log paycheck with the resident", where = "in a sit-down session", startOpen = false, onCancel, editTxnId, week, onSaved }) {
  const { openWindow } = useFloatingWindows();  // a new paycheck comes from an invoice: the Log Paycheck window walks staff through it
  const [open, setOpen] = useState(startOpen);
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [owed, setOwed] = useState(0);
  const [need, setNeed] = useState(null);
  const [touched, setTouched] = useState(false);
  const [exp, setExp] = useState([]);
  const [pick, setPick] = useState(null);
  const [edit, setEdit] = useState(null);
  const [anyway, setAnyway] = useState(false);
  const [orderNote, setOrderNote] = useState("");
  const isSuper = useIsSuper();
  const [noCash, setNoCash] = useState(false);
  const saving = useRef(false);
  const token = useRef(null);
  useEffect(() => {
    if (!open || !editTxnId) return;
    finApi.get(`/paycheck-lines/${editTxnId}`).then((d) => {
      setEdit(d); setOwed(d.loan_owed_now); setTouched(true);
      const sp = Object.fromEntries(KEYS.map(([k]) => [k, ""]));
      for (const k of Object.keys(d.split)) sp[k] = d.split[k] ? String(d.split[k]) : "";
      sp.tithe = d.tithe ? String(d.tithe) : "";
      setF({ ...blank(), pay_period_start: d.pay_period_start || "", pay_period_end: d.pay_period_end || "", employer: d.employer || "", gross_amount: String(d.paid), split: sp });
    }).catch((e) => toast.error(finErr(e)));
  }, [open, editTxnId]);
  useEffect(() => {
    if (!open || !week) return;
    const s = new Date(`${week}T12:00:00Z`); s.setUTCDate(s.getUTCDate() - 6);
    setF((x) => ({ ...x, pay_period_start: s.toISOString().slice(0, 10), pay_period_end: week, pay_date: week }));
  }, [open, week]);
  useEffect(() => {
    if (!open) return;
    finApi.get(`/waterfall/${residentId}`, week ? { week } : undefined).then((w) => setNeed(w.needs)).catch(() => {});
    if (editTxnId) return;
    finApi.get(`/residents/${residentId}/balances`).then((b) => setOwed(Math.max(-(b?.balances?.loan || 0), 0))).catch(() => {});
    if (!backfill) finApi.get("/expected-paychecks", { resident_id: residentId }).then((d) => setExp(d.entries || [])).catch(() => setExp([]));
  }, [open, residentId, backfill, editTxnId, week]);
  const choose = (e) => {
    setPick(e);
    setF((x) => ({ ...x, pay_period_start: e.period_start || "", pay_period_end: e.period_end || "", pay_date: e.pay_date || "", employer: e.vendor_name || "" }));
    setGross(String(e.amount));
  };
  const capped = need && { ...need, loan: Math.min(need.loan, owed) };
  const setGross = (v) => setF((x) => ({ ...x, gross_amount: v, split: !touched && capped ? allocate(v, capped) : x.split }));
  const warn = need ? orderBreaks(f.split, need) : [];
  const placed = Object.values(f.split).reduce((a, v) => a + (Number(v) || 0), 0);
  const left = Math.round(((Number(f.gross_amount) || 0) - placed) * 100) / 100;
  const skipped = !edit && warn.length > 0 && left === 0;
  const noteOk = letters(orderNote) >= 5;
  const blockOrder = skipped && !isSuper && !(anyway && noteOk);
  const useNormal = () => { setTouched(false); setAnyway(false); setF((x) => ({ ...x, split: allocate(x.gross_amount, capped) })); };
  const send = async (e) => {
    e.preventDefault();
    if (saving.current) return;
    saving.current = true; setBusy(true);
    if (edit) {
      try {
        const n = (k) => Number(f.split[k]) || 0;
        await finApi.post(`/paycheck-lines/${editTxnId}/resplit`, { split: { case_management: n("case_management"), rent: n("rent"), loan: n("loan"), savings: n("savings"), checking: n("checking") }, tithe: n("tithe"), note: f.note.trim() });
        toast.success("Paycheck split updated · balances updated"); setOpen(false); onDone?.();
      } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); saving.current = false; }
      return;
    }
    let locked = false;
    let pcId = null;
    try {
      if (pick) { await finApi.post(`/expected-paychecks/${pick.id}/lock`); locked = true; }
      const split = Object.fromEntries(Object.entries(f.split).map(([k, v]) => [k, Number(v) || 0]));
      const { note, hours, ...rest } = f;
      const base0 = backfill ? "Missing old-portal paycheck added while reconciling" : `Logged by staff ${where}`;
      const changed = pick && Math.abs(Number(f.gross_amount) - pick.amount) > 0.004;
      const base = pick ? `${base0} · from invoice #${pick.invoice_number} (${pick.vendor_name})${changed ? ` · amount changed from ${money(pick.amount)}` : ""}` : base0;
      token.current = token.current || (window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`);
      const pc = await finApi.post("/paychecks", { ...rest, hours: hours === "" ? null : Number(hours), resident_id: residentId, gross_amount: Number(f.gross_amount), split, notes: note.trim() ? `${base} · ${note.trim()}` : base, legacy_backfill: backfill, ...(week ? { for_week: week } : {}),
        ...(skipped && noteOk ? { order_note: orderNote.trim() } : {}), client_token: token.current, ...(isSuper && noCash ? { no_cash: true } : {}) });
      if (pc.status !== "verified") await finApi.patch(`/paychecks/${pc.id}/verify`, isSuper && noCash ? { no_cash: true } : {}); pcId = pc.id;
      if (pick) {
        const mark = () => finApi.post(`/expected-paychecks/${pick.id}/posted`, { paycheck_id: pc.id, amount: Number(f.gross_amount) });
        await mark().catch(mark); locked = false;
      }
      toast.success(`Paycheck ${money(pc.gross_amount)} logged and posted to the ledger`); if (pc.notice) toast.info(pc.notice, { id: "pc-invoice-pending" }); setF(blank()); setTouched(false); setPick(null); setAnyway(false); setOrderNote(""); token.current = null; setOpen(false); onSaved?.(pc); onDone?.();
    } catch (err) {
      if (locked && !pcId) finApi.post(`/expected-paychecks/${pick.id}/unlock`).catch(() => {});
      toast.error(finErr(err));
    } finally { setBusy(false); saving.current = false; }
  };
  const viaInvoice = !backfill && !editTxnId;  // a new paycheck comes from an invoice: the Log Paycheck window walks staff through it
  if (!open || viaInvoice) return (
    <button type="button" onClick={() => (viaInvoice ? openWindow("fin_paycheck_form", { title: "Log paycheck", residentId, ...(week ? { prefill: { pay_period_end: week } } : {}) }) : setOpen(true))} data-testid="ss-log-paycheck-open" className={`${btnGold} inline-flex items-center gap-1.5`}>
      <Banknote className="h-3.5 w-3.5" /> {label}</button>);
  const L = (label, el) => <label className="space-y-1 block"><span className="nds-label-dim text-[9px]">{label}</span>{el}</label>;
  return (
    <form onSubmit={send} className="p-4 border border-nex-gold/40 rounded-sm space-y-3" data-testid="ss-log-paycheck-form">
      <div className="font-serif text-nex-silver">{edit ? "Edit paycheck split" : "Log paycheck"}</div>
      {edit && <div data-testid="ss-pc-edit-info" className="text-[11px] text-nex-muted flex flex-wrap gap-x-4">
        {edit.gross != null && <span data-testid="ss-pc-edit-gross">Gross {money(edit.gross)}</span>}
        <span data-testid="ss-pc-edit-overhead">Agency overhead {money(edit.agency_overhead || 0)}</span>
        <span data-testid="ss-pc-edit-paid">Resident paid {money(edit.paid)}</span>
        <span>Tithe comes out of Cash in Hand</span>
        {edit.matched_statement && <span className="text-yellow-300">Matched to an uploaded statement</span>}</div>}
      {exp.length > 0 && <div className="space-y-1.5 p-3 border border-sky-400/30 bg-sky-500/[0.04] rounded-sm" data-testid="ss-pc-expected">
        <div className="nds-label-dim text-[9px]">Expected from invoices · pick one, check the amount, then confirm</div>
        {exp.map((e) => (
          <button key={e.id} type="button" onClick={() => choose(e)} data-testid={`ss-pc-expected-${e.id}`}
            className={`w-full text-left px-2 py-1.5 rounded-sm border text-xs flex flex-wrap gap-x-3 ${pick?.id === e.id ? "border-nex-gold text-nex-gold" : "border-white/10 text-nex-silver hover:border-white/30"}`}>
            <span className="font-medium">{e.vendor_name || "Employer"}</span><span className="text-nex-muted">{e.period_start} → {e.period_end}</span>
            <span className="text-nex-muted">pays {e.pay_date}</span><span className="ml-auto font-mono">{money(e.amount)}</span></button>))}
        {pick && Math.abs(Number(f.gross_amount) - pick.amount) > 0.004 && <p className="text-[11px] text-yellow-300" data-testid="ss-pc-expected-changed">Amount changed from the invoice's {money(pick.amount)} — it will be noted on the paycheck.</p>}
        {pick && <button type="button" onClick={() => { setPick(null); setF(blank()); setTouched(false); }} data-testid="ss-pc-expected-clear" className="font-mono text-[10px] uppercase text-nex-muted">Enter amount myself instead</button>}
      </div>}
      <div className="grid grid-cols-2 gap-2">
        {L("Period start", <input type="date" required value={f.pay_period_start} onChange={(e) => setF({ ...f, pay_period_start: e.target.value })} data-testid="ss-pc-start" className={`${field} w-full`} />)}
        {L("Period end", <input type="date" required value={f.pay_period_end} onChange={(e) => setF({ ...f, pay_period_end: e.target.value })} data-testid="ss-pc-end" className={`${field} w-full`} />)}
        {L("Pay date", <input type="date" value={f.pay_date} onChange={(e) => setF({ ...f, pay_date: e.target.value })} data-testid="ss-pc-pay-date" className={`${field} w-full`} />)}
        {L("Hours worked", <input type="number" min="0" step="0.25" value={f.hours} onChange={(e) => setF({ ...f, hours: e.target.value })} data-testid="ss-pc-hours" className={`${field} w-full`} />)}
        {L("Employer", <input value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value })} data-testid="ss-pc-employer" className={`${field} w-full`} />)}
        {L("Total take-home $", <input type="number" min="0.01" step="0.01" required readOnly={!!edit} value={f.gross_amount} onChange={(e) => setGross(e.target.value)} data-testid="ss-pc-gross" className={`${field} w-full ${edit ? "opacity-60" : ""}`} />)}
      </div>
      {L("Note", <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder={edit ? "Why the split changed (needed if the PACT Fee or Rent is below standard)" : "Optional"} data-testid="ss-pc-note" className={`${field} w-full`} />)}
      <div className="space-y-2 p-3 border border-white/10 rounded-sm">
        <div className="flex justify-between text-sm"><span className="text-nex-silver">Where every dollar goes</span>
          <span data-testid="ss-pc-left" className={!(Number(f.gross_amount) > 0) ? "text-nex-muted" : left === 0 ? "text-emerald-300" : "text-yellow-300"}>{!(Number(f.gross_amount) > 0) ? "Enter the take-home first" : left === 0 ? "All placed" : left > 0 ? `${money(left)} left to place` : `${money(-left)} over — take some back`}</span></div>
        {need && <div data-testid="ss-pc-waterfall" className="text-[11px] text-nex-muted flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>Payment order · due now:</span>
          <span data-testid="ss-pc-need-cm">1. PACT Fee {money(need.case_management)}</span>
          <span data-testid="ss-pc-need-rent">2. Rent {money(need.rent)}</span>
          <span data-testid="ss-pc-need-loc">3. Line of Credit {money(capped.loan)}</span>
          <span>4. Cash in Hand gets the rest</span>
          <button type="button" onClick={() => { setTouched(false); setF((x) => ({ ...x, split: allocate(x.gross_amount, capped) })); }} data-testid="ss-pc-apply-waterfall" className="font-mono text-[10px] uppercase tracking-[0.14em] text-nex-gold hover:underline">Apply payment order</button>
        </div>}
        {KEYS.map(([k, label]) => (
          <label key={k} className="flex items-center gap-3 text-sm"><span className="flex-1 text-nex-silver">{label}{k === "loan" && <span data-testid="ss-pc-loan-owed" className="ml-2 font-mono text-[10px] text-nex-muted">{money(owed)} owed</span>}{k === "loan" && (Number(f.split.loan) || 0) > owed + 0.005 && <span data-testid="ss-pc-loan-over" className="ml-2 font-mono text-[10px] text-yellow-300">More than the {money(owed)} owed</span>}</span>
            <input type="number" min="0" step="0.01" placeholder="0.00" value={f.split[k]} onChange={(e) => { setTouched(true); setF({ ...f, split: { ...f.split, [k]: e.target.value } }); }} data-testid={`ss-pc-split-${k}`} className={`${field} w-32 text-right`} /></label>))}
        {left > 0 && <button type="button" onClick={() => setF({ ...f, split: { ...f.split, checking: String(Math.round(((Number(f.split.checking) || 0) + left) * 100) / 100) } })} data-testid="ss-pc-rest-checking" className="font-mono text-[10px] uppercase tracking-[0.14em] text-nex-gold">Put the rest in Cash in Hand</button>}
        {!edit && warn.length > 0 && left !== 0 && warn.map((w) => <p key={w} data-testid="ss-pc-waterfall-warn" className="text-[11px] text-amber-300">{w}</p>)}
        {isSuper && !edit && <NoCashToggle on={noCash} set={setNoCash} testid="ss-pc-no-cash" />}
        {skipped && <OrderWarning warn={warn} split={f.split} normal={allocate(f.gross_amount, capped)} keys={KEYS} anyway={anyway} setAnyway={setAnyway} note={orderNote} setNote={setOrderNote} onNormal={useNormal} isSuper={isSuper} />}
      </div>
      <div className="flex justify-end gap-3">
        <button type="button" onClick={() => { setOpen(false); onCancel?.(); }} data-testid="ss-pc-cancel" className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
        <button type="submit" disabled={busy || !(Number(f.gross_amount) > 0) || left !== 0 || (Number(f.split.loan) || 0) > owed + 0.005 || blockOrder} data-testid="ss-pc-submit" className={btnGold}>{busy ? "Saving…" : edit ? "Save new split" : pick ? "Confirm paycheck" : "Log paycheck"}</button>
      </div>
    </form>
  );
}
