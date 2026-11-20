import React, { useState } from "react";
import { ChevronDown, History } from "lucide-react";

export const fmtDay = (d) => (d ? new Date(`${String(d).slice(0, 10)}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "Not set");
const createdDay = (iso) => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "America/New_York" });

const Cell = ({ label, children, testid }) => (
  <div data-testid={testid} className="min-w-0">
    <div className="font-mono text-[9px] uppercase tracking-[0.14em] text-slate-500">{label}</div>
    <div className="font-mono text-[11px] text-slate-200 truncate">{children}</div>
  </div>
);

/** Resolve By date with a dropdown of past dates (dates only — reasons live in the thread). */
const ResolveBy = ({ c, open, setOpen }) => {
  const hist = c.resolve_history || [];
  const late = c.resolve_by && !c.archived && c.resolve_by < new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
  return (
    <div data-testid={`comm-resolve-${c.id}`} className="min-w-0">
      <div className="font-mono text-[9px] uppercase tracking-[0.14em] text-slate-500">Resolve by</div>
      <button type="button" disabled={!hist.length} data-testid={`comm-resolve-toggle-${c.id}`} aria-expanded={open}
        onClick={(e) => { e.stopPropagation(); setOpen(!open); }}
        title={hist.length ? `Changed ${hist.length} time${hist.length === 1 ? "" : "s"} — show history` : undefined}
        className={`inline-flex items-center gap-1 font-mono text-[11px] ${late ? "text-red-300" : "text-nex-gold"} enabled:hover:brightness-125 disabled:cursor-default`}>
        <span data-testid={`comm-resolve-date-${c.id}`}>{fmtDay(c.resolve_by)}</span>
        {hist.length > 0 && <><History className="h-3 w-3" /><span className="text-[9px] text-slate-400">{hist.length}</span><ChevronDown className={`h-3 w-3 transition-transform ${open ? "rotate-180" : ""}`} /></>}
      </button>
    </div>
  );
};

/** Created · Start · Resolve By — always visible on the card front. */
export const CardDates = ({ c }) => {
  const [open, setOpen] = useState(false);
  const hist = c.resolve_history || [];
  return (
    <div className="border-t border-white/5 pt-2">
      <div data-testid={`comm-dates-${c.id}`} className="grid grid-cols-3 gap-2">
        <Cell label="Created" testid={`comm-created-${c.id}`}>{createdDay(c.created_at)}</Cell>
        <Cell label="Start" testid={`comm-start-${c.id}`}>{fmtDay(c.start_date)}</Cell>
        <ResolveBy c={c} open={open} setOpen={setOpen} />
      </div>
      {open && (
        <ul data-testid={`comm-resolve-history-${c.id}`} onClick={(e) => e.stopPropagation()}
          className="mt-2 border border-white/10 bg-navy-950 rounded-sm shadow-xl py-1">
          {[...hist].reverse().map((h, i) => (
            <li key={`${h.at}-${i}`} data-testid={`comm-resolve-history-row-${i}`} className="px-2.5 py-1 font-mono text-[10px] text-slate-300 flex items-center gap-1">
              <span className="text-slate-500 line-through">{fmtDay(h.from)}</span><span>→</span><span>{fmtDay(h.to)}</span>
            </li>))}
        </ul>
      )}
    </div>
  );
};
