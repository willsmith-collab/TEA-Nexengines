import React from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { weekStatus } from "./PayWeek";

const GROUPS = [
  ["wk", "This week", [["all", "All"], ["due", "Due · not reconciled"], ["done", "Reconciled"], ["off", "Off week / skipped"]]],
  ["pc", "Paycheck", [["all", "All"], ["yes", "Has paycheck"], ["no", "No paycheck"]]],
  ["job", "Employment", [["all", "All"], ["yes", "Employed"], ["no", "Not employed"]]],
];

export const matchFilters = (r, f) => (!f.wk || f.wk === "all" || weekStatus(r) === f.wk) && (f.pc === "all" || r.paycheck_this_week === (f.pc === "yes"))
  && (f.job === "all" || r.employed === (f.job === "yes"));

const shift = (iso, days) => { const d = new Date(`${iso}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + days); return d.toISOString().slice(0, 10); };

/** Log-paycheck defaults for the picked week: Sat→Fri dates, the week's invoice pay, and (past weeks) the week it counts in. */
const plus7 = (iso) => { const d = new Date(`${iso}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + 7); return d.toISOString().slice(0, 10); };
/** Residents paid the following week: a check turned in this week counts toward next week. */
export const weekPrefill = (wk, r) => ({ pay_period_start: wk.start, pay_period_end: wk.end,
  ...(wk.current ? (r?.pay_timing === "next_week" ? { for_week: plus7(wk.end) } : {}) : { for_week: wk.end }) });
export const formInvoices = (wk, r) => [...(r.week_invoices || []), ...(wk.current ? r.next_invoices || [] : [])];

export function WeekInvoiceChip({ resident: r }) {
  const ivs = r.week_invoices || [];
  if (!ivs.length) return null;
  return (
    <span data-testid={`fin-paycheck-week-invoice-${r.id}`} className="inline-flex flex-wrap gap-1">
      {ivs.map((x, i) => (
        <span key={`${x.invoice_number}-${i}`} data-testid={`fin-paycheck-week-invoice-${r.id}-${i}`} title={`${x.invoice_number} · ${x.vendor_name} · ${money(x.amount)}`}
          className="inline-flex px-2 py-0.5 rounded-full border border-sky-400/40 text-sky-300 font-mono text-[9px] tracking-[0.2em] uppercase whitespace-nowrap">
          {x.invoice_number} · {money(x.amount)}
        </span>))}
    </span>
  );
}

function WeekNav({ week, onWeek, busy }) {
  const go = (iso) => onWeek(iso === week.current_start ? "" : iso);
  const btn = "p-1 border border-white/15 rounded-sm text-nex-muted hover:text-nex-gold hover:border-nex-gold/50 transition-colors disabled:opacity-30 disabled:pointer-events-none";
  return (
    <div className="ml-auto flex items-center gap-1.5">
      <button type="button" disabled={busy} onClick={() => go(shift(week.start, -7))} data-testid="fin-paycheck-week-prev" aria-label="Previous week" className={btn}><ChevronLeft className="h-3.5 w-3.5" /></button>
      <span data-testid="fin-paycheck-filter-week" className={`font-mono text-[10px] px-1 ${week.current ? "text-nex-muted" : "text-nex-gold"}`}>{week.current ? "This week" : "Week"} · Sat {week.start} → Fri {week.end}</span>
      <button type="button" disabled={busy || week.current} onClick={() => go(shift(week.start, 7))} data-testid="fin-paycheck-week-next" aria-label="Next week" className={btn}><ChevronRight className="h-3.5 w-3.5" /></button>
      {!week.current && <button type="button" onClick={() => onWeek("")} data-testid="fin-paycheck-week-current" className="font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 border border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10 transition-colors">This week</button>}
    </div>
  );
}

export function PaycheckFilters({ value, onChange, residents, week, onWeek, busy }) {
  const count = (k, v) => residents.filter((r) => matchFilters(r, { ...value, [k]: v })).length;
  return (
    <div data-testid="fin-paycheck-filters" className="px-5 py-2 border-b border-white/10 flex flex-wrap items-center gap-x-5 gap-y-2">
      {GROUPS.map(([k, label, opts]) => (
        <div key={k} className="flex items-center gap-1.5">
          <span className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted mr-1">{label}</span>
          {opts.map(([v, l]) => (
            <button key={v} type="button" onClick={() => onChange({ ...value, [k]: v })} data-testid={`fin-paycheck-filter-${k}-${v}`}
              className={`font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 rounded-full border transition-colors ${value[k] === v ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>
              {l} · {count(k, v)}
            </button>
          ))}
        </div>
      ))}
      {week && <WeekNav week={week} onWeek={onWeek} busy={busy} />}
    </div>
  );
}

export function EmployedBox({ resident, onChanged, onNeedEmployer }) {
  const toggle = async (e) => {
    const employed = e.target.checked;
    if (employed && !resident.employer) { onNeedEmployer?.(resident.id); toast.error(`Pick who ${resident.first_name} works for first — or add a new employer from the dropdown`); return; }
    onChanged(resident.id, employed);
    try { await finApi.patch(`/residents/${resident.id}/employed`, { employed }); } catch (err) { onChanged(resident.id, !employed); toast.error(finErr(err)); }
  };
  return (
    <label className="inline-flex items-center gap-1.5 cursor-pointer font-mono text-[10px] tracking-[0.15em] uppercase text-nex-muted" title="Employed">
      <input type="checkbox" checked={!!resident.employed} onChange={toggle} data-testid={`fin-paycheck-employed-${resident.id}`} className="accent-[#d4af37] h-3.5 w-3.5" />
      <span className="hidden sm:inline">Employed</span>
    </label>
  );
}
