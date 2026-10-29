import React, { useState } from "react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { btnGold } from "@/components/nds/windows/finance/parts";

const field = "w-full bg-black/40 border border-white/15 px-2 py-1.5 text-xs text-white [color-scheme:dark] focus:border-nex-gold outline-none";
const pad = (n) => String(n).padStart(2, "0");
const local = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** Inline quick-book: resident, staff, date & time, session type. Creates a 30-minute session through the normal scheduler. */
export default function QuickBook({ pick, people, types, onDone, onCancel }) {
  const residents = people.filter((p) => p.kind === "resident");
  const staff = people.filter((p) => p.kind === "staff");
  const [f, setF] = useState({
    resident: pick.person.kind === "resident" ? pick.person.id : "", staff: pick.person.kind === "staff" ? pick.person.id : "",
    at: local(new Date(pick.start)), type: "case_management",
  });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    setBusy(true);
    const s = new Date(f.at);
    const r = residents.find((x) => x.id === f.resident);
    try {
      await schApi.post("/events", { title: `${types[f.type]?.label || "Session"} · ${r?.name || ""}`.trim(), event_type: f.type, start_time: s.toISOString(),
        end_time: new Date(s.getTime() + 30 * 60000).toISOString(), assigned_resident_ids: [f.resident], assigned_staff_ids: [f.staff] });
      toast.success("Booked");
      window.dispatchEvent(new CustomEvent("sch:changed"));
      onDone();
    } catch (e) { toast.error(schErr(e)); }
    setBusy(false);
  };
  return (
    <div data-testid="avail-quickbook" className="border border-nex-gold/50 bg-nex-gold/5 p-3 grid sm:grid-cols-4 gap-2 items-end">
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Resident</span>
        <select value={f.resident} onChange={set("resident")} className={field} data-testid="qb-resident"><option value="">Choose…</option>{residents.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Staff</span>
        <select value={f.staff} onChange={set("staff")} className={field} data-testid="qb-staff"><option value="">Choose…</option>{staff.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Date & time</span>
        <input type="datetime-local" value={f.at} onChange={set("at")} className={field} data-testid="qb-datetime" /></label>
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Session type</span>
        <select value={f.type} onChange={set("type")} className={field} data-testid="qb-type">{Object.entries(types).filter(([, t]) => t.category !== "work").map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</select></label>
      <div className="sm:col-span-4 flex gap-2 justify-end">
        <button type="button" onClick={onCancel} data-testid="qb-cancel" className="text-xs text-nex-muted px-3 py-1.5 hover:text-white">Cancel</button>
        <button type="button" onClick={save} disabled={busy || !f.resident || !f.staff || !f.at} data-testid="qb-confirm" className={`${btnGold} disabled:opacity-40`}>{busy ? "Booking…" : "Confirm booking"}</button>
      </div>
    </div>
  );
}
