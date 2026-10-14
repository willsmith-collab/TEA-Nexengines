import React, { useEffect, useState } from "react";
import { CalendarDays } from "lucide-react";
import { toast } from "sonner";
import { partnerSchApi, schErr, fmtDay, fmtTime, colorOf } from "@/lib/schApi";
import ScheduleList from "@/components/nds/windows/sch/ScheduleList";

const btn = "px-3 py-1.5 rounded-sm font-mono text-[10px] tracking-[0.18em] uppercase border transition-colors";

/** Partner portal card: next 5 relevant events; click opens the Schedule section. */
export function PartnerUpcoming({ onOpen }) {
  const [rows, setRows] = useState(null);
  useEffect(() => { partnerSchApi.get("/portal/partner/events", { limit: 5 }).then((d) => setRows(d.events)).catch(() => setRows([])); }, []);
  return (
    <button type="button" onClick={onOpen} data-testid="portal-upcoming" className="w-full text-left rounded-sm border border-white/10 bg-white/[0.02] p-4 hover:border-[#d4a017]/50 transition-colors">
      <div className="flex items-center gap-2 font-mono text-[10px] tracking-[0.2em] uppercase text-[#d4a017] mb-2"><CalendarDays className="h-3.5 w-3.5" /> Upcoming sessions</div>
      {rows == null ? <p className="text-xs text-white/40">Loading…</p> : rows.length ? (
        <ul className="space-y-1">{rows.map((e) => (
          <li key={e.id} data-testid={`portal-upcoming-${e.id}`} className="flex items-center gap-2 text-xs text-white/80">
            <span className="h-2 w-2 rounded-full shrink-0" style={{ background: colorOf(e) }} />
            <span className="font-mono text-[10px] text-white/45 w-28 shrink-0">{fmtDay(e.start_time)} {fmtTime(e.start_time)}</span>
            <span className="truncate">{e.title}</span>
          </li>))}</ul>
      ) : <p data-testid="portal-upcoming-empty" className="text-xs text-white/40">No upcoming sessions shared with you.</p>}
    </button>
  );
}

/** Partner schedule: scoped events; case-worker tier can book / cancel their assigned residents. */
export default function PartnerSchedule() {
  const [data, setData] = useState(null);
  const [pick, setPick] = useState({});
  const load = () => partnerSchApi.get("/portal/partner/events").then(setData).catch((e) => toast.error(schErr(e)));
  useEffect(() => { load(); }, []);
  const act = async (path, body, msg) => {
    try { await partnerSchApi.post(path, body); toast.success(msg); load(); }
    catch (e) { const d = e?.response?.data?.detail; toast.error(d?.message || schErr(e)); }
  };
  if (!data) return <p className="text-white/50 text-sm">Loading schedule…</p>;
  const action = (e) => (
    <div className="flex flex-wrap items-center gap-2">
      {e.my_residents.map((r) => (
        <span key={r.id} className="inline-flex items-center gap-1 text-[11px] text-white/70 border border-white/10 rounded-sm px-1.5 py-0.5">
          {r.name}{r.booked_by_me && data.can_book && <button type="button" onClick={() => act(`/portal/partner/cancel/${e.id}`, { resident_id: r.id }, "Booking cancelled")} data-testid={`portal-sch-cancel-${e.id}-${r.id}`} className="text-red-300 ml-1">×</button>}
        </span>
      ))}
      {data.can_book && !e.is_full && data.residents.length > 0 && <>
        <select data-testid={`portal-sch-resident-${e.id}`} value={pick[e.id] || ""} onChange={(ev) => setPick({ ...pick, [e.id]: ev.target.value })} className="bg-black/40 border border-white/15 rounded-sm text-xs text-white px-2 py-1">
          <option value="">Resident…</option>{data.residents.filter((r) => !e.my_residents.some((m) => m.id === r.id)).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
        </select>
        <button type="button" disabled={!pick[e.id]} onClick={() => act(`/portal/partner/book/${e.id}`, { resident_id: pick[e.id] }, "Resident booked")} data-testid={`portal-sch-book-${e.id}`} className={`${btn} border-[#d4a017]/60 text-[#d4a017] disabled:opacity-40`}>Book</button>
      </>}
      {e.is_full && <span className="font-mono text-[10px] uppercase text-red-300">Full</span>}
    </div>
  );
  return (
    <section data-testid="portal-schedule-partner" className="space-y-3">
      {!data.can_book && <p data-testid="portal-sch-readonly" className="text-xs text-white/50">View only. Booking residents needs case-worker access.</p>}
      <ScheduleList events={data.events} prefix="portal-sch" empty="No sessions are shared with you in the next 60 days." action={action} />
    </section>
  );
}
