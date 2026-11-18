import React, { useEffect, useRef, useState } from "react";
import { Archive, ArrowLeft, Pencil, RotateCcw, Send, BellOff, BellRing } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { fmtDateTime } from "@/lib/residentApi";
import { useAuth } from "@/lib/auth";
import { inputCls } from "@/components/nds/windows/resident/ui";
import { schChanged } from "@/components/nds/windows/sch/SchWindows";
import ActionItems from "./ActionItems";
import CardForm from "./CardForm";

const Bubble = ({ m, mine }) => (
  <div data-testid={`comm-msg-${m.id}`} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
    <div className={`max-w-[80%] px-3 py-2 rounded-lg ${mine ? "bg-nex-gold/15 border border-nex-gold/30" : "bg-white/[0.04] border border-white/10"}`}>
      <div className="text-[10px] text-nex-muted mb-0.5">{mine ? "You" : m.author?.name} · {fmtDateTime(m.at)}</div>
      <p className="text-[13px] text-nex-silver whitespace-pre-wrap">{m.body}</p>
    </div>
  </div>
);

const Thread = ({ card, onSent }) => {
  const me = useAuth().user?.id;
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [card.messages.length]);
  const send = async () => {
    setBusy(true);
    try { await schApi.post(`/comm/cards/${card.id}/messages`, { body }); setBody(""); onSent(); } catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <section data-testid="comm-thread" className="space-y-2">
      <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-gold">Thread · {card.messages.length}</p>
      <div className="space-y-2 max-h-[45vh] overflow-auto pr-1">
        {!card.messages.length && <p className="text-nex-muted text-[12px]">No messages yet — start the plan.</p>}
        {card.messages.map((m) => <Bubble key={m.id} m={m} mine={m.author?.id === me} />)}
        <div ref={end} />
      </div>
      {!card.archived && (
        <div className="flex gap-2 items-end">
          <textarea rows={2} value={body} onChange={(e) => setBody(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && body.trim()) send(); }}
            placeholder="Message the project team…" data-testid="comm-msg-input" className={inputCls} />
          <button type="button" onClick={send} disabled={busy || !body.trim()} data-testid="comm-msg-send" className="p-2.5 bg-nex-gold text-black rounded-sm disabled:opacity-40 hover:brightness-110 transition"><Send className="h-4 w-4" /></button>
        </div>
      )}
    </section>
  );
};

/** One project card: header, members, action items, thread. Only members reach this. */
export default function CardView({ id, onBack }) {
  const [res, reload] = useLoad(() => schApi.get(`/comm/cards/${id}`), [id]);
  const [editing, setEditing] = useState(false);
  const seen = res.data?.id;
  useEffect(() => { if (seen) schChanged(); }, [seen]); // opening marks it read → refresh unread badges
  if (res.error) return <div className="p-5"><ErrorBox testid="comm-card-error" error={res.error} onRetry={reload} /></div>;
  if (!res.data) return <Loading testid="comm-card-loading" />;
  const c = res.data;
  if (editing) return <CardForm card={c} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />;
  const flip = async () => {
    if (!c.archived && !window.confirm("Archive this project? It leaves the active list and its calendar entries; it stays searchable under Archived.")) return;
    try { await schApi.post(`/comm/cards/${c.id}/${c.archived ? "restore" : "archive"}`); schChanged(); toast.success(c.archived ? "Project restored" : "Project archived"); onBack(); } catch (e) { toast.error(schErr(e)); }
  };
  const mute = async () => {
    try { await schApi.post(`/comm/cards/${c.id}/mute`, { muted: !c.sms_muted }); toast.success(c.sms_muted ? "Texts from this card are back on" : "Texts from this card are muted for you"); reload(); } catch (e) { toast.error(schErr(e)); }
  };
  return (
    <div data-testid="comm-card-view" className="p-5 space-y-4 text-xs">
      <div className="flex items-center gap-2">
        <button type="button" onClick={onBack} data-testid="comm-card-back" className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><ArrowLeft className="h-3 w-3" /> All projects</button>
        {!c.archived && <button type="button" onClick={mute} data-testid="comm-card-mute" title={c.sms_muted ? "Texts from this card are off for you" : "Stop texts from this card (portal and email still work)"}
          className={`ml-auto inline-flex items-center gap-1 font-mono text-[10px] uppercase transition-colors ${c.sms_muted ? "text-amber-200 hover:text-amber-100" : "text-nex-muted hover:text-nex-gold"}`}>
          {c.sms_muted ? <><BellOff className="h-3 w-3" /> Texts muted</> : <><BellRing className="h-3 w-3" /> Mute texts</>}</button>}
        {c.pmc && !c.archived && <button type="button" onClick={() => setEditing(true)} data-testid="comm-card-edit" className=" inline-flex items-center gap-1 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><Pencil className="h-3 w-3" /> Edit</button>}
        {c.pmc && <button type="button" onClick={flip} data-testid={c.archived ? "comm-card-restore" : "comm-card-archive"} className={`${c.archived ? "ml-auto" : ""} inline-flex items-center gap-1 font-mono text-[10px] uppercase text-nex-muted hover:text-amber-200`} >
          {c.archived ? <><RotateCcw className="h-3 w-3" /> Restore</> : <><Archive className="h-3 w-3" /> Archive</>}</button>}
      </div>
      <div className="relative overflow-hidden bg-[rgba(17,26,46,0.75)] border border-white/[0.08] shadow-[0_8px_32px_0_rgba(0,0,0,0.37)] pt-4 pb-3 px-4">
        <span className="absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r from-cyan-400 to-teal-500" />
        <h3 data-testid="comm-card-title" className="font-serif text-lg font-bold text-slate-100 leading-tight">{c.title}{c.archived && <span className="ml-2 font-mono text-[10px] uppercase text-amber-200">archived</span>}</h3>
        {c.description && <p data-testid="comm-card-description" className="text-[13px] text-slate-400 whitespace-pre-wrap mt-1">{c.description}</p>}
        <p data-testid="comm-card-members" className="border-t border-white/5 pt-2 mt-2 font-mono text-[10px] uppercase tracking-[0.14em] text-slate-500">Members · <span className="normal-case tracking-normal text-slate-300">{c.members.map((m) => m.name).join(", ")}</span></p>
      </div>
      <ActionItems card={c} onChanged={reload} />
      <Thread card={c} onSent={reload} />
    </div>
  );
}
