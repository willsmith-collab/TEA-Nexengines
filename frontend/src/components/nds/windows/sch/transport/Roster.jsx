import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Trash2 } from "lucide-react";
import { schApi, schErr } from "@/lib/schApi";

const KIND = { staff: "Staff", partner: "Partners", resident: "Residents" };
const inp = "bg-black/40 border border-white/15 text-xs text-nex-silver px-2 py-1.5";

export default function Roster({ canEdit, day }) {
  const [rows, setRows] = useState([]);
  const [people, setPeople] = useState([]);
  const [f, setF] = useState({ who: "", date: day, start: "06:00", end: "14:00" });
  const load = useCallback(() => schApi.get("/transport/roster").then((d) => setRows(d.rows)).catch(() => {}), []);
  useEffect(() => { load(); if (canEdit) schApi.get("/transport/people").then((d) => setPeople(d.people)).catch(() => {}); }, [load, canEdit]);
  const add = async (e) => {
    e.preventDefault();
    const [person_kind, person_id] = f.who.split(":");
    try { await schApi.post("/transport/roster", { person_kind, person_id, date: f.date, start: f.start, end: f.end }); toast.success("Coordinator shift added"); load(); } catch (err) { toast.error(schErr(err)); }
  };
  const drop = async (id) => { try { await schApi.del(`/transport/roster/${id}`); load(); } catch (err) { toast.error(schErr(err)); } };
  return (
    <section data-testid="transport-roster" className="border border-white/10 p-3 space-y-3">
      <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-nex-gold">Coordinator roster</span>
      {canEdit && (
        <form onSubmit={add} className="flex flex-wrap gap-2 items-end">
          <select required value={f.who} onChange={(e) => setF({ ...f, who: e.target.value })} data-testid="transport-roster-person" className={`${inp} min-w-[14rem]`}>
            <option value="">Pick staff, a partner or a resident…</option>
            {Object.entries(KIND).map(([k, l]) => <optgroup key={k} label={l}>{people.filter((p) => p.kind === k).map((p) => <option key={p.id} value={`${k}:${p.id}`}>{p.name}</option>)}</optgroup>)}
          </select>
          <input type="date" required value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} data-testid="transport-roster-date" className={inp} />
          <input type="time" required value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} data-testid="transport-roster-start" className={inp} />
          <input type="time" required value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} data-testid="transport-roster-end" className={inp} />
          <button type="submit" data-testid="transport-roster-add" className="px-3 py-1.5 border border-nex-gold/60 text-nex-gold font-mono text-[10px] uppercase tracking-[0.16em] hover:bg-nex-gold/10">Add shift</button>
        </form>
      )}
      <ul className="divide-y divide-white/5">
        {rows.map((r) => (
          <li key={r.id} data-testid={`transport-roster-row-${r.id}`} className="flex items-center gap-3 py-1.5 text-sm">
            <span className="font-mono text-xs text-nex-muted w-24">{r.date}</span>
            <span className="font-mono text-xs text-nex-silver w-28">{r.start}–{r.end}</span>
            <span className="text-nex-silver flex-1">{r.name}</span>
            <span className="font-mono text-[10px] text-nex-muted">{KIND[r.person_kind]}</span>
            {canEdit && <button type="button" onClick={() => drop(r.id)} data-testid={`transport-roster-del-${r.id}`} className="text-nex-muted hover:text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>}
          </li>
        ))}
        {!rows.length && <li className="text-xs text-nex-muted py-2">No coordinator shifts from today on.</li>}
      </ul>
    </section>
  );
}
