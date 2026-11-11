import React from "react";

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const lbl = (s) => new Date(`${s}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

/** Week-ending Fridays: this week, next week and the last 16. */
export const fridays = () => {
  const t = new Date(); t.setHours(12, 0, 0, 0);
  t.setDate(t.getDate() + ((5 - t.getDay() + 7) % 7));
  return Array.from({ length: 18 }, (_, i) => { const d = new Date(t); d.setDate(t.getDate() + 7 - i * 7); return iso(d); });
};

export function WeekPick({ value, onChange, testid, className = "" }) {
  const cur = fridays()[1];
  return (
    <select value={value} onChange={onChange} data-testid={testid}
      className={`bg-black/40 border border-white/10 rounded-sm px-2 py-1.5 text-xs text-nex-silver focus:outline-none focus:border-nex-gold/60 w-full ${className}`}>
      <option value="">This week · ending {lbl(cur)}</option>
      {fridays().filter((d) => d !== cur).map((d) => <option key={d} value={d}>Week ending {lbl(d)}</option>)}
    </select>
  );
}
