import React, { useState } from "react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { btnGold } from "@/components/nds/windows/finance/parts";

const TZ = "America/New_York";
const field = "w-full bg-black/40 border border-white/15 px-2 py-1.5 text-xs text-white [color-scheme:dark] focus:border-nex-gold outline-none";
// datetime-local values are shown and read as New York time, matching the grid.
const nyInput = (iso) => new Date(iso).toLocaleString("sv-SE", { timeZone: TZ }).slice(0, 16).replace(" ", "T");
const fromNy = (v) => {
  const guess = new Date(`${v}:00Z`);
  const off = new Date(guess.toLocaleString("en-US", { timeZone: TZ })) - new Date(guess.toLocaleString("en-US", { timeZone: "UTC" }));
  return new Date(guess.getTime() - off);
};
const why = (e) => {
  const d = e?.response?.data?.detail;
  if (d && typeof d === "object") return [...(d.blocks || []), ...(d.warnings || [])][0]?.message || d.message || schErr(e);
  return schErr(e);
};

/** Inline quick-book: resident, staff, date & time, session type. Creates a 30-minute session through the normal scheduler. */
export default function QuickBook({ pick, people, types, onDone, onCancel }) {
  const residents = people.filter((p) => p.kind === "resident");
  const staff = people.filter((p) => p.kind === "staff");
  const [f, setF] = useState({ resident: pick.person.kind === "resident" ? pick.person.id : "", staff: pick.person.kind === "staff" ? pick.person.id : "", at: nyInput(pick.start), type: "case_management" });
  const [busy, setBusy] = useState(false);
  const [warn, setWarn] = useState(null);
  const set = (k) => (e) => { setWarn(null); setF({ ...f, [k]: e.target.value }); };
  const save = async (confirm = false) => {
    setBusy(true);
    const s = fromNy(f.at);
    const r = residents.find((x) => x.id === f.resident);
    try {
      await schApi.post("/events", { title: `${types[f.type]?.label || "Session"} · ${r?.name || ""}`.trim(), event_type: f.type, start_time: s.toISOString(),
        end_time: new Date(s.getTime() + 30 * 60000).toISOString(), assigned_resident_ids: [f.resident], assigned_staff_ids: [f.staff], ...(confirm ? { confirm_warnings: true } : {}) });
      toast.success("Booked");
      window.dispatchEvent(new CustomEvent("sch:changed"));
      onDone();
    } catch (e) {
      if (e?.response?.status === 409 && e.response.data?.detail?.code === "warning") setWarn(why(e));
      else toast.error(why(e));
    }
    setBusy(false);
  };
  return (
    <div data-testid="avail-quickbook" className="border border-nex-gold/50 bg-nex-gold/5 p-3 grid sm:grid-cols-4 gap-2 items-end">
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Resident</span>
        <select value={f.resident} onChange={set("resident")} className={field} data-testid="qb-resident"><option value="">Choose…</option>{residents.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Staff</span>
        <select value={f.staff} onChange={set("staff")} className={field} data-testid="qb-staff"><option value="">Choose…</option>{staff.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Date & time (ET)</span>
        <input type="datetime-local" value={f.at} onChange={set("at")} className={field} data-testid="qb-datetime" /></label>
      <label className="space-y-1"><span className="text-[10px] uppercase tracking-[0.15em] text-nex-muted">Session type</span>
        <select value={f.type} onChange={set("type")} className={field} data-testid="qb-type">{Object.entries(types).filter(([, t]) => t.category !== "work").map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</select></label>
      {warn && <p data-testid="qb-warning" className="sm:col-span-4 text-xs text-amber-200">{warn}</p>}
      <div className="sm:col-span-4 flex gap-2 justify-end">
        <button type="button" onClick={onCancel} data-testid="qb-cancel" className="text-xs text-nex-muted px-3 py-1.5 hover:text-white">Cancel</button>
        <button type="button" onClick={() => save(!!warn)} disabled={busy || !f.resident || !f.staff || !f.at} data-testid="qb-confirm" className={`${btnGold} disabled:opacity-40`}>{busy ? "Booking…" : warn ? "Book anyway" : "Confirm booking"}</button>
      </div>
    </div>
  );
}
