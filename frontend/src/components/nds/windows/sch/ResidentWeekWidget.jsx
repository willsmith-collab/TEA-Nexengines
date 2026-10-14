import React, { useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { schApi } from "@/lib/schApi";
import { SevenDayStrip } from "@/components/nds/windows/sch/ScheduleList";
import EventDetail from "@/components/nds/windows/sch/EventDetail";

/** Admin resident profile: next 7 days; click opens the Central Scheduler Event Detail panel. */
export default function ResidentWeekWidget({ residentId }) {
  const [events, setEvents] = useState([]);
  const [meta, setMeta] = useState(null);
  const [open, setOpen] = useState(null);
  const load = () => {
    const s = new Date(); s.setHours(0, 0, 0, 0);
    schApi.get("/events", { resident_id: residentId, start: s.toISOString(), end: new Date(s.getTime() + 7 * 86400000).toISOString() })
      .then((d) => setEvents(d.events)).catch(() => setEvents([]));
  };
  useEffect(() => { load(); }, [residentId]); // eslint-disable-line react-hooks/exhaustive-deps
  const show = (e) => { if (!meta) schApi.get("/meta").then(setMeta); setOpen(e.id); };
  return (
    <div data-testid="resident-week-widget" className="mt-3">
      <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted mb-1">Next 7 days · {events.length} event{events.length === 1 ? "" : "s"}</div>
      <SevenDayStrip events={events} prefix="resident-widget" onOpen={show} />
      {open && (
        <Dialog open onOpenChange={(o) => !o && setOpen(null)}>
          <DialogContent data-testid="resident-widget-detail" className="bg-[#0B1220] border-white/10 text-white max-w-md p-0">
            <DialogHeader className="sr-only"><DialogTitle>Event detail</DialogTitle></DialogHeader>
            {meta ? <EventDetail id={open} meta={meta} onClose={() => setOpen(null)} onEdit={() => {}} onChanged={load} /> : <p className="p-4 text-xs text-nex-muted">Loading…</p>}
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
