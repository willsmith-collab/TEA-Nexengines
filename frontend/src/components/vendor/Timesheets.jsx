import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { cvApi, cvErr, money } from "@/lib/vendorApi";
import { inputCls } from "@/pages/partner/PartnerLoginPage";

const DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const monday = (s) => { const d = new Date(`${s}T12:00:00`); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d; };
const weekDays = (s) => { const m = monday(s); return DAY.map((_, i) => { const d = new Date(m); d.setDate(m.getDate() + i); return iso(d); }); };
const lastWeek = () => { const d = new Date(); d.setDate(d.getDate() - 7); return iso(monday(iso(d))); };
export const TS_STATUS = { submitted: ["Submitted", "text-amber-300"], under_review: ["Under review", "text-sky-300"], approved: ["Approved", "text-emerald-300"],
  invoiced: ["Invoiced", "text-emerald-300"], returned: ["Sent back", "text-red-300"] };

const blank = () => ({ resident_id: "", week_start: lastWeek(), hours: {}, hourly_wage: "", tips: "", notes: "" });

/** Vendor: one resident's week — hours each day, hourly wage, tips (tips go fully to the resident). */
export function TimesheetsTab({ workers }) {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const days = useMemo(() => weekDays(f.week_start), [f.week_start]);
  const total = days.reduce((s, d) => s + (Number(f.hours[d]) || 0), 0);
  const load = () => cvApi.get("/timesheets").then((d) => setRows(d.timesheets)).catch(() => {});
  useEffect(() => { load(); }, []);
  const save = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      await cvApi.post("/timesheets", { resident_id: f.resident_id, week_start: days[0], hourly_wage: Number(f.hourly_wage), tips: Number(f.tips) || 0, notes: f.notes,
        days: days.map((d) => ({ date: d, hours: Number(f.hours[d]) || 0 })) });
      toast.success("Timesheet sent to TEA"); setF({ ...blank(), week_start: f.week_start }); load();
    } catch (err) { toast.error(cvErr(err)); }
    setBusy(false);
  };
  return (
    <div className="space-y-6" data-testid="vendor-timesheets">
      <form onSubmit={save} className="space-y-4 rounded-lg border border-white/10 p-4">
        <div className="grid sm:grid-cols-2 gap-3">
          <select data-testid="ts-worker" value={f.resident_id} onChange={(e) => setF({ ...f, resident_id: e.target.value })} className={inputCls}>
            <option value="">Which worker?</option>{workers.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select>
          <label className="text-xs text-white/50">Week worked (pick any day)
            <input type="date" data-testid="ts-week" value={f.week_start} max={iso(new Date())} onChange={(e) => e.target.value && setF({ ...f, week_start: e.target.value, hours: {} })} className={inputCls} /></label>
        </div>
        <div className="text-xs text-white/50" data-testid="ts-week-label">Week of {days[0]} → {days[6]}</div>
        <div className="grid grid-cols-4 sm:grid-cols-7 gap-2">
          {days.map((d, i) => (
            <label key={d} className="text-xs text-white/50 text-center">{DAY[i]}<span className="block text-[10px] text-white/30">{d.slice(5)}</span>
              <input type="number" step="0.25" min="0" max="24" placeholder="0" data-testid={`ts-hours-${i}`} value={f.hours[d] ?? ""}
                onChange={(e) => setF({ ...f, hours: { ...f.hours, [d]: e.target.value } })} className={`${inputCls} text-center`} /></label>))}
        </div>
        <div className="grid sm:grid-cols-3 gap-3">
          <label className="text-xs text-white/50">Hourly wage ($)<input type="number" step="0.01" min="0.01" data-testid="ts-wage" value={f.hourly_wage} onChange={(e) => setF({ ...f, hourly_wage: e.target.value })} className={inputCls} /></label>
          <label className="text-xs text-white/50">Tips received ($)<input type="number" step="0.01" min="0" data-testid="ts-tips" value={f.tips} onChange={(e) => setF({ ...f, tips: e.target.value })} className={inputCls} /></label>
          <div className="text-sm self-end pb-3" data-testid="ts-total">{total.toFixed(2)} h · <b>{money(total * (Number(f.hourly_wage) || 0))}</b>{Number(f.tips) > 0 && <span className="text-white/50"> + {money(f.tips)} tips</span>}</div>
        </div>
        <input placeholder="Notes for TEA (optional)" data-testid="ts-notes" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} className={inputCls} />
        <p className="text-[11px] text-white/40">Tips go fully to the resident and are not part of the pay split.</p>
        <button type="submit" disabled={busy || !f.resident_id || !total || !Number(f.hourly_wage)} data-testid="ts-submit" className="w-full rounded-md bg-[#d4a017] text-black font-semibold py-3 disabled:opacity-40">Submit timesheet</button>
      </form>
      <ul className="divide-y divide-white/5" data-testid="ts-list">
        {rows.map((x) => { const [l, c] = TS_STATUS[x.status] || [x.status, ""]; return (
          <li key={x.id} className="py-2 flex flex-wrap justify-between gap-2 text-sm" data-testid={`ts-row-${x.id}`}>
            <span>{x.week_start} → {x.week_end} · {x.resident_name} · <b>{x.total_hours} h × {money(x.hourly_wage)} = {money(x.wages)}</b>{x.tips > 0 ? ` · ${money(x.tips)} tips` : ""}</span>
            <span className={`text-xs ${c}`} data-testid={`ts-status-${x.id}`}>{l}{x.status === "returned" && x.review_note ? ` · ${x.review_note}` : ""}</span></li>); })}
        {!rows.length && <li className="py-2 text-sm text-white/40">No timesheets yet.</li>}
      </ul>
    </div>
  );
}
