import React from "react";
import { CalendarPlus, StickyNote, Trash2 } from "lucide-react";
import PeoplePick from "./PeoplePick";

const inp = "w-full bg-black/40 border border-white/15 rounded-sm px-2 py-1 text-sm text-white focus:outline-none focus:border-nex-gold/60";

/** One proposed calendar event, editable before dispatch. */
export function EventItem({ e, i, set, remove, staff, residents }) {
  const up = (k) => (ev) => set({ ...e, [k]: k === "duration_minutes" ? +ev.target.value : ev.target.value });
  return (
    <div data-testid={`dispatch-event-${i}`} className="border border-white/10 rounded-sm p-3 space-y-2 bg-white/[0.02]">
      <div className="flex items-center gap-2">
        <CalendarPlus className="h-4 w-4 text-nex-gold shrink-0" />
        <input value={e.title} onChange={up("title")} data-testid={`dispatch-event-title-${i}`} className={inp} />
        <button type="button" onClick={remove} data-testid={`dispatch-event-delete-${i}`} className="text-nex-muted hover:text-red-300"><Trash2 className="h-4 w-4" /></button>
      </div>
      <div className="grid grid-cols-3 gap-2">
        <input type="date" value={e.date} onChange={up("date")} data-testid={`dispatch-event-date-${i}`} className={inp} />
        <input type="time" value={e.start_time} onChange={up("start_time")} data-testid={`dispatch-event-time-${i}`} className={inp} />
        <select value={e.duration_minutes} onChange={up("duration_minutes")} data-testid={`dispatch-event-duration-${i}`} className={inp}>
          {[...new Set([15, 30, 45, 60, 90, 120, 180, 240, e.duration_minutes])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} hr`}</option>)}
        </select>
      </div>
      <PeoplePick options={staff} value={e.staff_ids} onChange={(v) => set({ ...e, staff_ids: v })} testid={`dispatch-event-staff-${i}`} placeholder="Staff" />
      <PeoplePick options={residents} value={e.resident_ids} onChange={(v) => set({ ...e, resident_ids: v })} testid={`dispatch-event-residents-${i}`} placeholder="Residents" />
    </div>
  );
}

/** One proposed staff-only note card, editable before dispatch. */
export function NoteItem({ n, i, set, remove, staff, residents }) {
  return (
    <div data-testid={`dispatch-note-${i}`} className="border border-white/10 rounded-sm p-3 space-y-2 bg-white/[0.02]">
      <div className="flex items-center gap-2">
        <StickyNote className="h-4 w-4 text-nex-gold shrink-0" />
        <input value={n.title} onChange={(ev) => set({ ...n, title: ev.target.value })} data-testid={`dispatch-note-title-${i}`} className={inp} />
        <button type="button" onClick={remove} data-testid={`dispatch-note-delete-${i}`} className="text-nex-muted hover:text-red-300"><Trash2 className="h-4 w-4" /></button>
      </div>
      <textarea value={n.content} onChange={(ev) => set({ ...n, content: ev.target.value })} rows={4} data-testid={`dispatch-note-content-${i}`} className={inp} />
      <select value={n.resident_id || ""} onChange={(ev) => set({ ...n, resident_id: ev.target.value || null })} data-testid={`dispatch-note-resident-${i}`} className={inp}>
        <option value="">Not about one resident</option>
        {residents.map((r) => <option key={r.id} value={r.id}>About: {r.name}</option>)}
      </select>
      <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-nex-muted">Who can see it · staff only, never residents</div>
      <PeoplePick options={staff} value={n.member_ids} onChange={(v) => set({ ...n, member_ids: v })} testid={`dispatch-note-members-${i}`} placeholder="Add people" />
    </div>
  );
}
