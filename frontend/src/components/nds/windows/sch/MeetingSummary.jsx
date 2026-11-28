import React, { useMemo, useState } from "react";
import { Check, ChevronDown, ChevronRight } from "lucide-react";
import { schApi } from "@/lib/schApi";
import { useLoad } from "@/components/nds/windows/finance/parts";

// Meeting types only: no work shifts, church/spiritual, fitness, recreation or classes.
const MEETINGS = new Set(["case_management", "house_meeting", "life_skills", "program_milestone", "meeting", "intake_interview", "volunteer_orientation"]);

/** Sidebar summary: meetings in the shown range + everyone who has them (with counts). Tap people to show their events (several at once). */
export default function MeetingSummary({ meta, range, value, onChange, me, label }) {
  const [open, setOpen] = useState(true);
  const [q, setQ] = useState("");
  const [res] = useLoad(() => schApi.get("/events", { ...range, status: "active,completed" }), [JSON.stringify(range)]);
  const evs = useMemo(() => (res.data?.events || []).filter((e) => !e.busy && MEETINGS.has(e.event_type)), [res.data]);
  const people = useMemo(() => {
    const nm = Object.fromEntries([...meta.staff, ...meta.partners].map((p) => [p.id, p.name]));
    const rn = Object.fromEntries(meta.residents.map((r) => [r.id, r.name]));
    const n = {};
    evs.forEach((e) => {
      (e.assigned_staff_ids || []).forEach((id) => { n[`s:${id}`] = (n[`s:${id}`] || 0) + 1; });
      (e.assigned_resident_ids || []).forEach((id) => { n[`r:${id}`] = (n[`r:${id}`] || 0) + 1; });
    });
    return Object.entries(n).map(([k, c]) => {
      const [kind, id] = [k[0], k.slice(2)];
      return { key: k, kind, id, count: c, name: kind === "s" ? (id === me ? `${nm[id] || "Me"} (me)` : nm[id] || "Staff member") : rn[id] || "Resident" };
    }).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  }, [evs, meta, me]);
  const sids = value.staff_ids || [];
  const rids = value.resident_ids || [];
  const on = (p) => (p.kind === "s" ? sids : rids).includes(p.id);
  const justMe = sids.length === 1 && sids[0] === me && !rids.length;
  const toggle = (p) => {
    if (justMe && p.id !== me) { onChange({ ...value, staff_ids: p.kind === "s" ? [p.id] : [], resident_ids: p.kind === "r" ? [p.id] : [] }); return; }
    const k = p.kind === "s" ? "staff_ids" : "resident_ids";
    const cur = value[k] || [];
    onChange({ ...value, [k]: cur.includes(p.id) ? cur.filter((x) => x !== p.id) : [...cur, p.id] });
  };
  const shown = people.filter((p) => p.name.toLowerCase().includes(q.toLowerCase()));
  return (
    <div data-testid="sch-meeting-summary" className="border border-nex-gold/25 bg-nex-gold/[0.04] rounded-sm">
      <button type="button" onClick={() => setOpen(!open)} data-testid="sch-meeting-summary-toggle" className="w-full flex items-center gap-1.5 px-2 py-2 text-left">
        {open ? <ChevronDown className="h-3 w-3 text-nex-gold" /> : <ChevronRight className="h-3 w-3 text-nex-gold" />}
        <span className="font-mono text-[10px] tracking-[0.18em] uppercase text-nex-muted flex-1">Meetings {label}</span>
        <span data-testid="sch-meeting-total" className="text-white font-semibold">{res.data ? evs.length : "…"}</span>
      </button>
      {open && <div className="px-2 pb-2 space-y-1">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a person…" data-testid="sch-meeting-search"
          className="w-full bg-black/40 border border-white/10 rounded-sm px-2 py-1 text-[11px] text-white focus:outline-none focus:border-nex-gold/50" />
        <div className="max-h-64 overflow-y-auto">
          {shown.map((p) => (
            <button key={p.key} type="button" onClick={() => toggle(p)} data-testid={`sch-meeting-person-${p.id}`} aria-pressed={on(p)}
              className={`w-full flex items-center gap-1.5 px-1.5 py-1 rounded-sm text-left text-[11px] ${on(p) ? "bg-nex-gold/15 text-white" : "text-white/75 hover:bg-white/5"}`}>
              <span className={`h-3 w-3 grid place-items-center border rounded-[2px] ${on(p) ? "border-nex-gold bg-nex-gold text-black" : "border-white/25"}`}>{on(p) && <Check className="h-2.5 w-2.5" />}</span>
              <span className="flex-1 truncate">{p.name}{p.kind === "r" && <span className="text-nex-muted"> · resident</span>}</span>
              <span data-testid={`sch-meeting-count-${p.id}`} className="font-mono text-nex-gold">{p.count}</span>
            </button>
          ))}
          {res.data && !shown.length && <p className="text-[10px] text-nex-muted px-1 py-1">No one has meetings in this range</p>}
        </div>
      </div>}
    </div>
  );
}
