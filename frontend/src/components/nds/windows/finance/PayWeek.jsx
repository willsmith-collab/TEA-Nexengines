import React from "react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";

const shift = (iso, days) => { const d = new Date(`${iso}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + days); return d.toISOString().slice(0, 10); };

/** done = paycheck for this week, or cash handed out / reconciled this week (even for an earlier work week) · due = should see us and hasn't · off = every-2-weeks off week or skipped · none = no work logged. */
export const weekStatus = (r) => {
  if (r.reconciled_week || r.paycheck_this_week) return "done";
  if (!(r.week_invoices?.length || r.work_hours || r.employed)) return "none";  // employed residents are expected even before this week's invoice is logged
  if (!r.pay_due_week || r.week_skip) return "off";
  return "due";
};

const PILL = {
  due: ["Due · not reconciled", "border-amber-400/60 text-amber-200 bg-amber-500/10"],
  done: ["Reconciled", "border-emerald-400/60 text-emerald-300 bg-emerald-500/10"],
  off: [null, "border-slate-400/40 text-slate-300 bg-white/5"],
};

/** Reconciled must stand on an invoice: shows the invoice(s) behind it, or a warning when one is missing. */
function ReconciledInvoices({ r }) {
  const shown = new Set((r.week_invoices || []).map((x) => x.invoice_number));
  const list = r.reconciled_by || [];
  const ivs = [...new Set(list.map((x) => x.invoice).filter((i) => i && !shown.has(i)))];
  const missing = list.filter((x) => !x.invoice);
  return (
    <span className="inline-flex flex-wrap gap-1">
      {ivs.map((i) => (
        <span key={i} data-testid={`fin-paycheck-rec-invoice-${r.id}-${i}`} title={list.filter((x) => x.invoice === i).map((x) => `${x.employer || ""} · work to ${x.period_end}`).join("\n")}
          className="inline-flex px-2 py-0.5 rounded-full border border-sky-400/40 text-sky-300 font-mono text-[9px] tracking-[0.2em] uppercase whitespace-nowrap">{i}{(() => { const pay = list.filter((x) => x.invoice === i).reduce((a, x) => a + (x.pay || 0), 0); return pay ? ` · ${money(pay)}` : ""; })()}</span>))}
      {missing.length > 0 && (
        <span data-testid={`fin-paycheck-rec-noinvoice-${r.id}`} title={missing.map((x) => `${x.employer || "Paycheck"} · ${x.period_end} · no invoice attached`).join("\n")}
          className="inline-flex px-2 py-0.5 rounded-full border border-red-400/60 text-red-300 bg-red-500/10 font-mono text-[9px] tracking-[0.2em] uppercase whitespace-nowrap">No invoice{missing.length > 1 ? ` · ${missing.length}` : ""}</span>)}
    </span>
  );
}

export function WeekStatusPill({ r }) {
  const s = weekStatus(r);
  if (s === "none") return null;
  if (s === "done") return <><span data-testid={`fin-paycheck-weekstatus-${r.id}`} className={`font-mono text-[9px] tracking-[0.16em] uppercase px-2 py-0.5 rounded-full border whitespace-nowrap ${PILL.done[1]}`}>Reconciled</span><ReconciledInvoices r={r} /></>;
  const [label, cls] = PILL[s];
  const text = label || (r.week_skip ? "Skipped" : "Off week · every 2 wks");
  return <span data-testid={`fin-paycheck-weekstatus-${r.id}`} title={r.week_skip ? `Skipped: ${r.week_skip.note} · ${r.week_skip.by?.name || ""}` : undefined}
    className={`font-mono text-[9px] tracking-[0.16em] uppercase px-2 py-0.5 rounded-full border whitespace-nowrap ${cls}`}>{text}</span>;
}

/** Weekly (default) or every two weeks, plus a per-week Skip with a reason. */
export function PayWeekControls({ r, week, onChanged }) {
  const value = r.pay_schedule !== "biweekly" ? "weekly" : r.pay_due_week ? "bi_on" : "bi_off";
  const setSchedule = async (v) => {
    const body = v === "weekly" ? { schedule: "weekly" } : { schedule: "biweekly", on_week: v === "bi_on" ? week.start : shift(week.start, -7) };
    try { await finApi.patch(`/residents/${r.id}/pay-schedule`, body); toast.success(v === "weekly" ? "Sees you weekly" : `Every 2 weeks · ${v === "bi_on" ? "on" : "off"} this week`); onChanged(); } catch (e) { toast.error(finErr(e)); }
  };
  const skip = async () => {
    if (r.week_skip) {
      try { await finApi.del(`/residents/${r.id}/skip-week/${week.start}`); toast.success("Skip removed"); onChanged(); } catch (e) { toast.error(finErr(e)); }
      return;
    }
    const note = window.prompt(`Why won't ${r.first_name} see you this week (${week.start} → ${week.end})?`);
    if (!note || note.trim().length < 3) { if (note !== null) toast.error("Add a short reason (3+ letters)"); return; }
    try { await finApi.post(`/residents/${r.id}/skip-week`, { week_start: week.start, note: note.trim() }); toast.success(`${r.first_name} skipped this week`); onChanged(); } catch (e) { toast.error(finErr(e)); }
  };
  return (
    <div className="flex items-center gap-1.5">
      <select value={value} onChange={(e) => setSchedule(e.target.value)} data-testid={`fin-paycheck-schedule-select-${r.id}`} aria-label="How often they see you" title="Weekly, or every 2 weeks (on / off this week)"
        className="bg-black/40 border border-white/15 rounded-sm px-1.5 py-1 font-mono text-[10px] text-nex-silver focus:outline-none focus:border-nex-gold/60">
        <option value="weekly">Weekly</option>
        <option value="bi_on">2 wks · on</option>
        <option value="bi_off">2 wks · off</option>
      </select>
      {!(r.reconciled_week || r.paycheck_this_week) && (
        <button type="button" onClick={skip} data-testid={`fin-paycheck-skip-${r.id}`} title={r.week_skip ? `Skipped: ${r.week_skip.note} · click to undo` : "Note they won't see you this week"}
          className={`font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 border rounded-sm transition-colors ${r.week_skip ? "border-slate-400/50 text-slate-200 bg-white/5" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>
          {r.week_skip ? "Unskip" : "Skip"}
        </button>
      )}
    </div>
  );
}

const fmtDay = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

/** When the check they turn in pays: this week, or next week's rent and cash. Paychecks/invoices on the other week are blocked. */
export function PayTimingSelect({ r, onChanged }) {
  const save = async (v) => {
    try { await finApi.patch(`/residents/${r.id}/pay-timing`, { timing: v || null }); toast.success(v === "next_week" ? `${r.first_name}'s check pays the following week` : v ? `${r.first_name}'s check pays the same week` : "Pay timing cleared"); onChanged(); }
    catch (e) { toast.error(finErr(e)); }
  };
  return (
    <select value={r.pay_timing || ""} onChange={(e) => save(e.target.value)} data-testid={`fin-paycheck-timing-select-${r.id}`} aria-label="Which week their check pays" title="Which week the check they turn in pays"
      className={`bg-black/40 border rounded-sm px-1.5 py-1 font-mono text-[10px] focus:outline-none focus:border-nex-gold/60 ${r.pay_timing ? "border-white/15 text-nex-silver" : "border-amber-400/50 text-amber-200"}`}>
      <option value="">Paid · not set</option>
      <option value="this_week">Paid same week</option>
      <option value="next_week">Paid next week</option>
    </select>
  );
}

/** An invoice turned in this week that pays the wrong week for the resident's pay timing, with a one-tap move. */
export function WrongWeekPills({ r, onChanged }) {
  const move = async (w) => {
    try { await finApi.post(`/invoice-week/${w.invoice_id}`, { week: w.should, note: `Resident is paid ${r.pay_timing === "next_week" ? "the following week" : "the same week"}` }); toast.success(`Invoice ${w.invoice_number} now pays the week ending ${fmtDay(w.should)}`); onChanged(); }
    catch (e) { toast.error(finErr(e)); }
  };
  return (r.wrong_week || []).map((w) => (
    <span key={w.invoice_id} data-testid={`fin-paycheck-wrong-week-${r.id}-${w.invoice_number}`} className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border border-red-400/60 text-red-200 bg-red-500/10 font-mono text-[9px] tracking-[0.12em] uppercase whitespace-nowrap">
      Wrong week · {w.invoice_number} pays {fmtDay(w.pays)}, should be {fmtDay(w.should)}
      <button type="button" onClick={() => move(w)} data-testid={`fin-paycheck-wrong-week-fix-${r.id}-${w.invoice_number}`} className="underline hover:text-white">Move</button>
    </span>
  ));
}
