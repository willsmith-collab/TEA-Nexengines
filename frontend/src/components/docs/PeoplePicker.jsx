import React, { useEffect, useMemo, useState } from "react";
import { Search, X } from "lucide-react";
import { docsApi } from "@/lib/docsApi";
import { field } from "@/components/nds/windows/finance/parts";

const TYPE = { resident: "Resident", staff: "Staff", partner: "Partner", contract_vendor: "Vendor" };
const key = (p) => `${p.type}:${p.id}`;

/** Pick anyone in the system (residents, staff, partners, vendors) by name; value is [{type, id, name}]. */
export function PeoplePicker({ value, onChange, testid = "docs-people" }) {
  const [all, setAll] = useState([]);
  const [q, setQ] = useState("");
  useEffect(() => { docsApi.get("/people").then((d) => setAll(d.people)).catch(() => setAll([])); }, []);
  const picked = new Set(value.map(key));
  const hits = useMemo(() => {
    const s = q.trim().toLowerCase();
    return s ? all.filter((p) => !picked.has(key(p)) && p.name.toLowerCase().includes(s)).slice(0, 8) : [];
  }, [q, all, value]); // eslint-disable-line react-hooks/exhaustive-deps
  const add = (p) => { onChange([...value, { type: p.type, id: p.id, name: p.name }]); setQ(""); };
  return (
    <div className="space-y-2" data-testid={testid}>
      {!!value.length && <div className="flex flex-wrap gap-1.5">{value.map((p) => (
        <span key={key(p)} data-testid={`${testid}-chip-${p.id}`} className="inline-flex items-center gap-1 text-xs px-2 py-0.5 border border-nex-gold/40 text-nex-silver rounded-sm">
          {p.name} <span className="text-nex-muted">· {TYPE[p.type]}</span>
          <button type="button" onClick={() => onChange(value.filter((x) => key(x) !== key(p)))} data-testid={`${testid}-remove-${p.id}`} className="text-nex-muted hover:text-red-300"><X className="h-3 w-3" /></button>
        </span>))}</div>}
      <div className="relative">
        <Search className="h-3.5 w-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-nex-muted" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a name to add a person" data-testid={`${testid}-search`} className={`${field} pl-7 w-full`} />
        {!!hits.length && <ul className="absolute z-20 mt-1 w-full bg-[#0b1220] border border-white/15 rounded-sm max-h-56 overflow-auto">{hits.map((p) => (
          <li key={key(p)}><button type="button" onClick={() => add(p)} data-testid={`${testid}-option-${p.id}`} className="w-full text-left px-3 py-1.5 text-sm text-nex-silver hover:bg-white/5">
            {p.name} <span className="text-xs text-nex-muted">· {TYPE[p.type]}</span></button></li>))}</ul>}
        {q.trim() && !hits.length && <div className="text-xs text-nex-muted mt-1" data-testid={`${testid}-none`}>No one matches "{q}"</div>}
      </div>
    </div>
  );
}
