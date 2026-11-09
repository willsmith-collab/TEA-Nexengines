import React, { useState } from "react";
import { CalendarClock, Check, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { inputCls } from "@/components/nds/windows/resident/ui";
import { schChanged } from "@/components/nds/windows/sch/SchWindows";

const when = (i) => i.all_day ? `Due ${i.due_date}` : `${i.due_date} · ${new Date(i.start_time).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}–${new Date(i.end_time).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} · blocks time`;

const AddItem = ({ cardId, onDone }) => {
  const [f, setF] = useState({ title: "", due_date: "", from: "", to: "" });
  const [busy, setBusy] = useState(false);
  const add = async () => {
    setBusy(true);
    try {
      const timed = f.from && f.to;
      await schApi.post(`/comm/cards/${cardId}/items`, { title: f.title, due_date: f.due_date, ...(timed ? { start_time: new Date(`${f.due_date}T${f.from}`).toISOString(), end_time: new Date(`${f.due_date}T${f.to}`).toISOString() } : {}) });
      setF({ title: "", due_date: "", from: "", to: "" }); schChanged(); onDone();
    } catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="comm-item-form" className="grid grid-cols-2 sm:grid-cols-[1fr_auto_auto_auto_auto] gap-1.5 items-center">
      <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="New action item" data-testid="comm-item-title" className={`${inputCls} col-span-2 sm:col-span-1`} />
      <input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} data-testid="comm-item-date" className={inputCls} />
      <input type="time" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} title="Optional start — makes it an event" data-testid="comm-item-from" className={inputCls} />
      <input type="time" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} title="Optional end" data-testid="comm-item-to" className={inputCls} />
      <button type="button" onClick={add} disabled={busy || !f.title.trim() || !f.due_date || !!f.from !== !!f.to} data-testid="comm-item-add"
        className="px-3 py-2 bg-nex-gold text-black font-mono text-[10px] uppercase tracking-[0.15em] rounded-sm disabled:opacity-40 hover:brightness-110 transition">Add</button>
      <p className="col-span-2 sm:col-span-5 font-mono text-[10px] text-nex-muted">Adds one entry to the Scheduler calendar for the card's members. Add a start and end time to make it an event — everyone else sees that time as Busy.</p>
    </div>
  );
};

/** Action items with due dates: the card is the source of truth for their calendar entries. */
export default function ActionItems({ card, onChanged }) {
  const pmc = card.pmc && !card.archived;
  const act = async (fn) => { try { await fn(); schChanged(); onChanged(); } catch (e) { toast.error(schErr(e)); } };
  return (
    <section data-testid="comm-items" className="space-y-2">
      <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-gold inline-flex items-center gap-1.5"><CalendarClock className="h-3 w-3" /> Action items · {card.items.filter((i) => !i.done).length} open</p>
      {!card.items.length && <p className="text-nex-muted text-[12px]">No action items yet.</p>}
      <ul className="space-y-1">
        {card.items.map((i) => (
          <li key={i.id} data-testid={`comm-item-${i.id}`} className="flex items-center gap-2 px-2.5 py-1.5 border border-white/10 rounded-sm">
            <button type="button" disabled={!pmc} onClick={() => act(() => schApi.patch(`/comm/items/${i.id}`, { done: !i.done }))} data-testid={`comm-item-done-${i.id}`}
              className={`h-4 w-4 shrink-0 border rounded-sm flex items-center justify-center transition-colors ${i.done ? "bg-emerald-500/80 border-emerald-400" : "border-white/30 hover:border-nex-gold"}`}>{i.done && <Check className="h-3 w-3 text-black" />}</button>
            <span className={`text-[12px] ${i.done ? "line-through text-nex-muted" : "text-nex-silver"}`}>{i.title}</span>
            <span className="ml-auto font-mono text-[10px] text-nex-muted">{when(i)}</span>
            {pmc && <button type="button" onClick={() => window.confirm(`Remove "${i.title}" and its calendar entry?`) && act(() => schApi.del(`/comm/items/${i.id}`))} data-testid={`comm-item-remove-${i.id}`} className="text-nex-muted hover:text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>}
          </li>
        ))}
      </ul>
      {pmc && <AddItem cardId={card.id} onDone={onChanged} />}
    </section>
  );
}
