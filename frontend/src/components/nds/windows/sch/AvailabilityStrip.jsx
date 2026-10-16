import React, { useEffect, useState } from "react";
import { schApi, fmtTime, fromLocalInput, toLocalInput } from "@/lib/schApi";

/** Free/busy strip for everyone picked: green = all free, red = someone busy (hover for who), gold ring = chosen time. Tap a slot to move the meeting there. */
export default function AvailabilityStrip({ residentIds, staffIds, start, end, excludeId, onPick }) {
  const [d, setD] = useState(null);
  const day = start ? start.slice(0, 10) : "";
  const key = `${day}|${residentIds.join(",")}|${staffIds.join(",")}`;
  useEffect(() => {
    if (!day || (!residentIds.length && !staffIds.length)) { setD(null); return; }
    const p = new URLSearchParams({ date: day, resident_ids: residentIds.join(","), staff_ids: staffIds.join(",") });
    if (excludeId) p.set("exclude_event_id", excludeId);
    let live = true;
    schApi.get(`/availability?${p}`).then((x) => live && setD(x)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [key, excludeId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  const names = Object.fromEntries(d.people.map((p) => [p.id, p.name]));
  const s = start ? fromLocalInput(start) : null;
  const e = end ? fromLocalInput(end) : null;
  const chosen = (x) => s && e && new Date(x.start_time) < new Date(e) && new Date(x.end_time) > new Date(s);
  const clashes = [...new Set(d.slots.filter(chosen).flatMap((x) => x.busy_ids))];
  const pick = (x) => {
    const dur = s && e ? new Date(e) - new Date(s) : 3600000;
    onPick(toLocalInput(x.start_time), toLocalInput(new Date(new Date(x.start_time).getTime() + dur).toISOString()));
  };
  return (
    <div data-testid="sch-availability" className="border border-white/10 rounded-sm p-2 space-y-2">
      <div className="flex flex-wrap items-center gap-3 font-mono text-[10px] tracking-[0.16em] uppercase text-nex-muted">
        <span>Availability · {d.people.length} people · {new Date(`${d.date}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}</span>
        <span className="inline-flex items-center gap-1"><i className="w-2.5 h-2.5 bg-emerald-500/70 inline-block" /> all free</span>
        <span className="inline-flex items-center gap-1"><i className="w-2.5 h-2.5 bg-red-500/70 inline-block" /> someone busy</span>
        <span className="inline-flex items-center gap-1"><i className="w-2.5 h-2.5 ring-2 ring-nex-gold inline-block" /> your time</span>
      </div>
      <div className="grid gap-0.5" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(40px, 1fr))" }} data-testid="sch-availability-slots">
        {d.slots.map((x) => {
          const who = x.busy_ids.map((i) => names[i]).join(", ");
          return (
            <button key={x.start_time} type="button" onClick={() => pick(x)} data-testid={`sch-slot-${x.start_time.slice(11, 16)}`}
              title={`${fmtTime(x.start_time)} — ${x.free ? "everyone free" : `busy: ${who}`}`}
              className={`h-9 text-[9px] font-mono leading-none flex flex-col items-center justify-center transition-colors ${x.free ? "bg-emerald-500/25 hover:bg-emerald-500/50 text-emerald-100" : "bg-red-500/30 hover:bg-red-500/45 text-red-100"} ${chosen(x) ? "ring-2 ring-inset ring-nex-gold" : ""}`}>
              {fmtTime(x.start_time).replace(":00", "").replace(" ", "")}
              {!x.free && <span className="opacity-80">{x.busy_ids.length}</span>}
            </button>
          );
        })}
      </div>
      <p data-testid="sch-availability-summary" className={`text-xs ${clashes.length ? "text-red-300" : "text-emerald-300"}`}>
        {clashes.length ? `Busy at your chosen time: ${clashes.map((i) => names[i]).join(", ")}` : "Everyone picked is free at your chosen time."}
      </p>
    </div>
  );
}
