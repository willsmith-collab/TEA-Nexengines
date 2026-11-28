import React, { useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

const KIND = { staff: "Staff", partner: "Partner", resident_leader: "Resident Leader", resident: "Resident" };

/** Searchable multi-pick of people (chips + popover list). */
export default function PeoplePick({ options, value, onChange, testid, placeholder = "Add people" }) {
  const [q, setQ] = useState("");
  const byId = Object.fromEntries(options.map((o) => [o.id, o]));
  const shown = options.filter((o) => o.name.toLowerCase().includes(q.toLowerCase())).slice(0, 60);
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <div className="flex flex-wrap items-center gap-1" data-testid={testid}>
      {value.map((id) => (
        <span key={id} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-white/10 text-[11px] text-white">
          {byId[id]?.name || "Unknown"}
          <button type="button" onClick={() => toggle(id)} data-testid={`${testid}-remove-${id}`} className="text-nex-muted hover:text-white"><X className="h-3 w-3" /></button>
        </span>
      ))}
      <Popover>
        <PopoverTrigger asChild>
          <button type="button" data-testid={`${testid}-open`} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-white/15 text-[11px] text-nex-muted hover:text-white">
            {placeholder} <ChevronDown className="h-3 w-3" /></button>
        </PopoverTrigger>
        <PopoverContent className="w-72 p-2 bg-black/95 border-white/15" align="start">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search…" data-testid={`${testid}-search`}
            className="w-full mb-2 bg-black/40 border border-white/15 rounded-sm px-2 py-1 text-sm text-white focus:outline-none" />
          <div className="max-h-64 overflow-auto">
            {shown.map((o) => (
              <label key={o.id} className="flex items-center gap-2 px-1 py-1 text-sm text-nex-silver hover:bg-white/5 cursor-pointer">
                <input type="checkbox" checked={value.includes(o.id)} onChange={() => toggle(o.id)} data-testid={`${testid}-opt-${o.id}`} className="accent-nex-gold" />
                <span className="flex-1 truncate">{o.name}</span><span className="text-[9px] text-nex-muted uppercase">{KIND[o.kind] || ""}</span>
              </label>
            ))}
            {!shown.length && <p className="text-xs text-nex-muted p-2">No match</p>}
          </div>
        </PopoverContent>
      </Popover>
    </div>
  );
}
