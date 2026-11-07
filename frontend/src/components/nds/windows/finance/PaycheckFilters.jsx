import React from "react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";

const GROUPS = [
  ["pc", "Paycheck this week", [["all", "All"], ["yes", "Has paycheck"], ["no", "No paycheck"]]],
  ["job", "Employment", [["all", "All"], ["yes", "Employed"], ["no", "Not employed"]]],
];

export const matchFilters = (r, f) => (f.pc === "all" || r.paycheck_this_week === (f.pc === "yes"))
  && (f.job === "all" || r.employed === (f.job === "yes"));

export function PaycheckFilters({ value, onChange, residents, week }) {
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
      {week && <span data-testid="fin-paycheck-filter-week" className="ml-auto font-mono text-[10px] text-nex-muted">Week {week.start} → {week.end}</span>}
    </div>
  );
}

export function EmployedBox({ resident, onChanged }) {
  const toggle = async (e) => {
    const employed = e.target.checked;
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
