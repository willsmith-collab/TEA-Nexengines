import React from "react";
import { colorOf } from "@/lib/schApi";
import { field } from "@/components/nds/windows/finance/parts";

/** Sidebar filters: event type (by category), resident, staff, location, date range. */
export default function Filters({ meta, value, onChange }) {
  const set = (k, v) => onChange({ ...value, [k]: v });
  const types = value.types || [];
  const toggle = (k) => set("types", types.includes(k) ? types.filter((x) => x !== k) : [...types, k]);
  return (
    <aside data-testid="sch-filters" className="w-full md:w-56 shrink-0 border-r border-white/10 overflow-y-auto p-3 space-y-3 text-xs">
      <div className="flex justify-between items-center">
        <span className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Filters</span>
        <button type="button" onClick={() => onChange({})} data-testid="sch-filters-clear" className="text-nex-gold text-[10px]">Clear</button>
      </div>
      {Object.entries(meta.categories).map(([ck, cl]) => (
        <div key={ck} className="space-y-0.5">
          <div className="flex items-center gap-1.5 text-[10px] text-nex-muted uppercase tracking-wider"><span className="h-2 w-2 rounded-full" style={{ background: colorOf({ category: ck }) }} />{cl}</div>
          {Object.entries(meta.event_types).filter(([, t]) => t.category === ck).map(([k, t]) => (
            <label key={k} className="flex items-center gap-1.5 text-white/80 cursor-pointer pl-3">
              <input type="checkbox" data-testid={`sch-filter-type-${k}`} checked={types.includes(k)} onChange={() => toggle(k)} />{t.label}
            </label>
          ))}
        </div>
      ))}
      <select data-testid="sch-filter-resident" className={`${field} w-full`} value={value.resident_id || ""} onChange={(e) => set("resident_id", e.target.value)}>
        <option value="">Any resident</option>{meta.residents.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select>
      <select data-testid="sch-filter-staff" className={`${field} w-full`} value={value.staff_id || ""} onChange={(e) => set("staff_id", e.target.value)}>
        <option value="">Any staff</option>{meta.staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
      <select data-testid="sch-filter-location" className={`${field} w-full`} value={value.location || ""} onChange={(e) => set("location", e.target.value)}>
        <option value="">Any location</option>{meta.locations.map((l) => <option key={l}>{l}</option>)}
      </select>
      <label className="block text-nex-muted">From<input type="date" data-testid="sch-filter-from" className={`${field} w-full mt-1`} value={value.from || ""} onChange={(e) => set("from", e.target.value)} /></label>
      <label className="block text-nex-muted">To<input type="date" data-testid="sch-filter-to" className={`${field} w-full mt-1`} value={value.to || ""} onChange={(e) => set("to", e.target.value)} /></label>
      <label className="flex items-center gap-1.5 text-white/80"><input type="checkbox" data-testid="sch-filter-show-cancelled" checked={!!value.show_cancelled} onChange={(e) => set("show_cancelled", e.target.checked)} /> Show cancelled</label>
    </aside>
  );
}
