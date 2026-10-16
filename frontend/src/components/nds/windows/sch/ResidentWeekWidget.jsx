import React, { useCallback, useEffect, useState } from "react";
import { schApi } from "@/lib/schApi";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { SevenDayStrip } from "@/components/nds/windows/sch/ScheduleList";
import { openEventDetail, useSchChanged } from "@/components/nds/windows/sch/SchWindows";

/** Admin resident profile: next 7 days; click opens the Central Scheduler event detail in its own window. */
export default function ResidentWeekWidget({ residentId }) {
  const [events, setEvents] = useState([]);
  const { openWindow } = useFloatingWindows();
  const load = useCallback(() => {
    const s = new Date(); s.setHours(0, 0, 0, 0);
    schApi.get("/events", { resident_id: residentId, start: s.toISOString(), end: new Date(s.getTime() + 7 * 86400000).toISOString() })
      .then((d) => setEvents(d.events)).catch(() => setEvents([]));
  }, [residentId]);
  useEffect(() => { load(); }, [load]);
  useSchChanged(load);
  return (
    <div data-testid="resident-week-widget" className="mt-3">
      <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted mb-1">Next 7 days · {events.length} event{events.length === 1 ? "" : "s"}</div>
      <SevenDayStrip events={events} prefix="resident-widget" onOpen={(e) => openEventDetail(openWindow, e)} />
    </div>
  );
}
