import React from "react";

export const PERIODS = [["week", "Week"], ["month", "Month"], ["all", "All time"]];

/** Week | Month | All time — the selected one is highlighted. */
export default function PeriodToggle({ value, onChange, testid, busy }) {
  return (
    <div role="tablist" data-testid={testid} aria-busy={busy || undefined} className="inline-flex rounded-sm border border-white/15 overflow-hidden">
      {PERIODS.map(([k, l]) => (
        <button key={k} type="button" role="tab" aria-selected={value === k} onClick={() => value !== k && onChange(k)} data-testid={`${testid}-${k}`}
          className={`px-3 py-1.5 font-mono text-[0.6rem] uppercase tracking-[0.16em] transition-colors ${value === k ? "bg-nex-gold/20 text-nex-gold" : "text-nex-chrome hover:text-nex-silver hover:bg-white/5"}`}>{l}</button>))}
    </div>
  );
}
