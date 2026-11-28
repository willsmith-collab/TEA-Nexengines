import React, { useEffect, useState } from "react";
import { FileText, Loader2, Plus, Send } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { EventItem, NoteItem } from "./StagingItems";

const nextDay = () => { const d = new Date(); d.setDate(d.getDate() + 1); return d.toLocaleDateString("en-CA"); };
const blankEvent = () => ({ title: "New event", date: nextDay(), start_time: "09:00", duration_minutes: 60, staff_ids: [], resident_ids: [], notes: "" });
const blankNote = () => ({ title: "New note", content: "", resident_id: null, member_ids: [] });

function Column({ title, testid, items, add, children }) {
  return (
    <div className="space-y-3" data-testid={testid}>
      <div className="flex items-center"><h4 className="font-mono text-[11px] uppercase tracking-[0.18em] text-nex-gold mr-auto">{title} · {items.length}</h4>
        <button type="button" onClick={add} data-testid={`${testid}-add`} className="inline-flex items-center gap-1 text-[11px] text-nex-muted hover:text-white"><Plus className="h-3 w-3" /> Add</button></div>
      {children}
      {!items.length && <p className="text-sm text-nex-muted">Nothing proposed.</p>}
    </div>
  );
}

/** Step 3: review everything before anything is written. */
export default function DispatchStaging({ session, draft, onDone }) {
  const [events, setEvents] = useState(draft.events);
  const [notes, setNotes] = useState(draft.notes);
  const [dir, setDir] = useState({ people: [], residents: [] });
  const [busy, setBusy] = useState(false);
  const [showDoc, setShowDoc] = useState(false);
  useEffect(() => { schApi.get("/dispatch/people").then(setDir).catch(() => {}); }, []);
  const staff = dir.people.filter((p) => p.kind !== "resident_leader");
  const seers = dir.people;
  const setAt = (arr, fn) => (i) => (v) => fn(arr.map((x, j) => (j === i ? v : x)));
  const dropAt = (arr, fn) => (i) => () => fn(arr.filter((_, j) => j !== i));
  const approve = async () => {
    if (notes.some((n) => !n.content.trim())) { toast.error("Every note card needs some content"); return; }
    setBusy(true);
    try { onDone(await schApi.post(`/dispatch/sessions/${session.id}/approve`, { events, notes })); }
    catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4" data-testid="dispatch-staging">
      <button type="button" onClick={() => setShowDoc(!showDoc)} data-testid="dispatch-doc-toggle" className="inline-flex items-center gap-2 text-sm text-nex-gold hover:underline">
        <FileText className="h-4 w-4" /> {showDoc ? "Hide" : "Show"} the cleaned-up document · {draft.document.title}</button>
      {showDoc && <div data-testid="dispatch-doc" className="border border-white/10 rounded-sm p-4 bg-white/[0.02] max-h-80 overflow-auto space-y-3">
        {draft.document.sections.map((s, i) => <div key={i}><p className="text-white font-semibold text-sm">{s.heading}</p><p className="text-sm text-nex-silver whitespace-pre-wrap">{s.body}</p></div>)}
      </div>}
      <div className="grid lg:grid-cols-2 gap-6">
        <Column title="Proposed Calendar Events" testid="dispatch-events-col" items={events} add={() => setEvents([...events, blankEvent()])}>
          {events.map((e, i) => <EventItem key={i} e={e} i={i} set={setAt(events, setEvents)(i)} remove={dropAt(events, setEvents)(i)} staff={staff} residents={dir.residents} />)}
        </Column>
        <Column title="Proposed Note Cards" testid="dispatch-notes-col" items={notes} add={() => setNotes([...notes, blankNote()])}>
          {notes.map((n, i) => <NoteItem key={i} n={n} i={i} set={setAt(notes, setNotes)(i)} remove={dropAt(notes, setNotes)(i)} staff={seers} residents={dir.residents} />)}
        </Column>
      </div>
      <div className="flex items-center gap-3 border-t border-white/10 pt-4">
        <p className="text-[11px] text-nex-muted mr-auto">Events go on the calendar and everyone on them gets a text. Note cards go to Communications, seen only by the people picked (and you).</p>
        <button type="button" onClick={approve} disabled={busy || (!events.length && !notes.length)} data-testid="dispatch-approve"
          className="px-5 py-2 bg-nex-gold text-black text-sm font-semibold rounded-sm disabled:opacity-40 inline-flex items-center gap-2">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} Approve and Dispatch
        </button>
      </div>
    </div>
  );
}
