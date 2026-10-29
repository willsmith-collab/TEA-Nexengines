import React, { useState } from "react";
import { addDays, addMonths, addWeeks, format } from "date-fns";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { schApi } from "@/lib/schApi";
import { ErrorBox, Loading, btnGold, useLoad } from "@/components/nds/windows/finance/parts";
import { useSchChanged } from "@/components/nds/windows/sch/SchWindows";
import QuickBook from "./QuickBook";

const STEP = { day: addDays, week: addWeeks, month: addMonths };

function Cell({ c, person, col, onPick, id }) {
  const n = c.booked.length;
  const tip = n ? c.booked.map((b) => b.title).join(" · ") : c.free ? "Available" : person.on_property ? "Not available" : "Not on property";
  return (
    <button type="button" title={tip} disabled={!c.free} onClick={() => onPick({ person, start: col.start })} data-testid={id}
      className={`relative h-7 w-full min-w-[34px] border border-black/40 ${c.free ? "bg-emerald-500/70 hover:bg-emerald-400 cursor-pointer" : "bg-white/10 cursor-default"}`}>
      {n > 0 && <span className={`absolute top-0.5 right-0.5 min-w-[14px] h-[14px] px-0.5 rounded-full text-[9px] leading-[14px] font-bold ${c.booked.some((b) => b.work) ? "bg-sky-400 text-black" : "bg-nex-gold text-black"}`}>{c.booked.some((b) => b.work) && n === 1 ? "W" : n}</span>}
    </button>
  );
}

/** Availability: everyone down the side, slots or days across. Green = free, grey = not, badge = already booked (W = work). */
export default function AvailabilityCard() {
  const [view, setView] = useState("day");
  const [anchor, setAnchor] = useState(new Date());
  const [pick, setPick] = useState(null);
  const day = new Date(anchor).toLocaleDateString("en-CA", { timeZone: "America/New_York" });
  const [g, reload] = useLoad(() => schApi.get("/availability-grid", { view, date: day }), [view, day]);
  const [meta] = useLoad(() => schApi.get("/meta"), []);
  useSchChanged(reload);
  const title = view === "month" ? format(anchor, "MMMM yyyy") : view === "week" ? `Week of ${format(addDays(anchor, -((anchor.getDay() + 6) % 7)), "MMM d, yyyy")}` : format(anchor, "EEEE, MMM d, yyyy");
  const d = g.data;
  return (
    <div data-testid="sch-availability" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex border border-white/10 overflow-hidden">
          {["day", "week", "month"].map((v) => (
            <button key={v} type="button" onClick={() => { setView(v); setPick(null); }} aria-pressed={view === v} data-testid={`avail-view-${v}`}
              className={`px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.15em] ${view === v ? "bg-nex-gold text-black" : "text-nex-muted hover:text-white"}`}>{v}</button>
          ))}
        </div>
        <button type="button" onClick={() => setAnchor(new Date())} data-testid="avail-today" className={btnGold}>Today</button>
        <button type="button" onClick={() => setAnchor((a) => STEP[view](a, -1))} data-testid="avail-prev" className="p-1 text-nex-silver"><ChevronLeft className="h-4 w-4" /></button>
        <button type="button" onClick={() => setAnchor((a) => STEP[view](a, 1))} data-testid="avail-next" className="p-1 text-nex-silver"><ChevronRight className="h-4 w-4" /></button>
        <span data-testid="avail-title" className="text-sm text-white font-semibold">{title}</span>
        <span className="ml-auto flex items-center gap-3 text-[10px] text-nex-muted">
          <span className="inline-flex items-center gap-1"><i className="w-3 h-3 bg-emerald-500/70" />Available</span>
          <span className="inline-flex items-center gap-1"><i className="w-3 h-3 bg-white/10" />Not available</span>
          <span className="inline-flex items-center gap-1"><i className="w-3 h-3 rounded-full bg-nex-gold" />Booked</span>
          <span className="inline-flex items-center gap-1"><i className="w-3 h-3 rounded-full bg-sky-400" />Work</span>
        </span>
      </div>
      {pick && d && meta.data && <QuickBook key={`${pick.person.id}-${pick.start}`} pick={pick} people={d.people} types={meta.data.event_types} onCancel={() => setPick(null)} onDone={() => { setPick(null); reload(); }} />}
      {g.error ? <ErrorBox testid="avail-error" error={g.error} onRetry={reload} /> : !d ? <Loading testid="avail-loading" /> : (
        <div className="overflow-auto max-h-[60vh] border border-white/10" data-testid="avail-grid">
          <table className="border-collapse text-[11px]">
            <thead className="sticky top-0 z-10 bg-[#0b0f1a]">
              <tr><th className="sticky left-0 z-20 bg-[#0b0f1a] text-left px-2 py-1.5 text-nex-muted font-normal min-w-[170px]">Person</th>
                {d.columns.map((c) => <th key={c.start} className="px-0.5 py-1.5 text-nex-muted font-normal whitespace-nowrap">{c.label}</th>)}</tr>
            </thead>
            <tbody>
              {d.people.map((p) => (
                <tr key={p.id} data-testid={`avail-row-${p.id}`}>
                  <td className="sticky left-0 z-[5] bg-[#0b0f1a] px-2 py-0.5 whitespace-nowrap text-nex-silver">
                    {p.name} <span className={`ml-1 text-[9px] uppercase tracking-wide ${p.kind === "staff" ? "text-sky-300" : "text-nex-muted"}`}>{p.kind}</span>
                    {!p.on_property && <span className="ml-1 text-[9px] text-amber-300">off property</span>}
                  </td>
                  {p.cells.map((c, i) => <td key={i} className="p-0"><Cell c={c} person={p} col={d.columns[i]} onPick={setPick} id={`avail-cell-${p.id}-${i}`} /></td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
