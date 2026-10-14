import React from "react";

/** Checkbox multi-select with a search box (residents / staff). */
export default function PeoplePicker({ label, people, value, onChange, testid }) {
  const [q, setQ] = React.useState("");
  const list = people.filter((p) => p.name.toLowerCase().includes(q.toLowerCase()));
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <div data-testid={testid} className="border border-white/10 rounded-sm">
      <div className="flex items-center justify-between px-2 py-1 border-b border-white/10">
        <span className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">{label} · {value.length}</span>
        <input data-testid={`${testid}-search`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" className="bg-transparent text-xs text-white outline-none w-24" />
      </div>
      <div className="max-h-28 overflow-y-auto p-1">
        {list.map((p) => (
          <label key={p.id} className="flex items-center gap-2 px-1 py-0.5 text-xs text-white/85 cursor-pointer hover:bg-white/5">
            <input type="checkbox" data-testid={`${testid}-opt-${p.id}`} checked={value.includes(p.id)} onChange={() => toggle(p.id)} /> {p.name}
          </label>
        ))}
        {!list.length && <div className="text-xs text-nex-muted px-1">None</div>}
      </div>
    </div>
  );
}
