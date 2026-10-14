import React, { useEffect, useState } from "react";
import { schApi } from "@/lib/schApi";

const TZ = "America/New_York";
const day = (iso) => new Date(iso).toLocaleDateString("en-US", { timeZone: TZ, weekday: "short", month: "short", day: "numeric", year: "numeric" });
const time = (iso) => new Date(iso).toLocaleTimeString("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit" });
const labelCls = "font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted mb-2";

const EventRow = ({ e, types }) => {
  const [open, setOpen] = useState(false);
  const staff = (e.legacy?.staff || []).map((s) => s.name || s.email).filter(Boolean);
  return (
    <div data-testid={`calendar-event-${e.id}`} className="border border-white/10">
      <button data-testid={`calendar-event-toggle-${e.id}`} onClick={() => setOpen((o) => !o)}
        className="w-full text-left p-2 hover:bg-white/[0.03] transition-colors">
        <div className="flex items-center gap-2 text-sm text-nex-silver">
          <span className="flex-1">{e.title}</span>
          {e.legacy_import && <span data-testid={`calendar-event-legacy-${e.id}`} className="font-mono text-[9px] tracking-widest uppercase text-nex-gold border border-nex-gold/40 px-1.5 py-0.5">Imported</span>}
        </div>
        <div className="text-xs text-nex-muted">
          {day(e.start_time)} · {time(e.start_time)}–{time(e.end_time)} ET · {types[e.event_type]?.label || e.event_type} · {e.status}
        </div>
      </button>
      {open && (
        <div data-testid={`calendar-event-detail-${e.id}`} className="px-3 pb-3 space-y-1 text-xs text-nex-muted">
          {e.notes && <p className="whitespace-pre-wrap text-nex-silver">{e.notes}</p>}
          {staff.length > 0 && <p>Staff (old platform): {staff.join(", ")}</p>}
          {e.legacy?.original_title && e.legacy.original_title !== e.title && <p>Original title: “{e.legacy.original_title}”</p>}
          {e.legacy?.created_by_email && <p>Created on old platform by {e.legacy.created_by_email}</p>}
        </div>
      )}
    </div>
  );
};

export default function CalendarTab({ resident }) {
  const [events, setEvents] = useState(null);
  const [types, setTypes] = useState({});
  useEffect(() => {
    schApi.get("/events", { resident_id: resident.id, status: "active,completed,cancelled" })
      .then((d) => setEvents([...d.events].reverse())).catch(() => setEvents([]));
    schApi.get("/meta").then((m) => setTypes(m.event_types || {})).catch(() => {});
  }, [resident.id]);
  if (!events) return <p data-testid="calendar-loading" className="text-sm text-nex-muted">Loading…</p>;
  return (
    <div data-testid="calendar-tab" className="space-y-3">
      <p className="text-[11px] text-nex-muted">Read-only · shows what the Scheduler holds for this resident · times in Eastern</p>
      <div className={labelCls} data-testid="calendar-count">{events.length} event{events.length === 1 ? "" : "s"} · newest first</div>
      {events.length ? events.map((e) => <EventRow key={e.id} e={e} types={types} />)
        : <p data-testid="calendar-empty" className="text-sm text-nex-muted">No events in the Scheduler yet.</p>}
    </div>
  );
}
