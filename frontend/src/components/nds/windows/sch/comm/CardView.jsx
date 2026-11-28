import { openDispatchPdf } from "@/components/nds/windows/SmartDispatchContent";
import NoteDraft from "./NoteDraft";
import React, { useEffect, useRef, useState } from "react";
import { Archive, ArrowLeft, Pencil, RotateCcw, Send, BellOff, BellRing, FileText, Paperclip, X } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { fmtDateTime } from "@/lib/residentApi";
import { useAuth } from "@/lib/auth";
import { inputCls } from "@/components/nds/windows/resident/ui";
import { schChanged } from "@/components/nds/windows/sch/SchWindows";
import ActionItems from "./ActionItems";
import CardForm from "./CardForm";
import { CardDates, fmtDay } from "./CardDates";

const MAX_FILES = 5;
const MAX_MB = 20;
const kb = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

const openPdf = async (cardId, f) => {
  const tab = window.open("", "_blank");
  try {
    const url = URL.createObjectURL(await schApi.blob(`/comm/cards/${cardId}/files/${f.id}`));
    if (tab) tab.location.href = url; else window.location.href = url;
  } catch (e) { tab?.close(); toast.error(schErr(e)); }
};

const Bubble = ({ m, mine, cardId }) => (
  <div data-testid={`comm-msg-${m.id}`} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
    <div className={`max-w-[80%] px-3 py-2 rounded-lg ${mine ? "bg-nex-gold/15 border border-nex-gold/30" : "bg-white/[0.04] border border-white/10"}`}>
      <div className="text-[10px] text-nex-muted mb-0.5">{mine ? "You" : m.author?.name} · {fmtDateTime(m.at)}</div>
      {m.resolve_change && <div data-testid={`comm-msg-resolve-${m.id}`} className="mb-1 inline-flex items-center gap-1 px-1.5 py-0.5 rounded-sm border border-nex-gold/40 bg-nex-gold/10 font-mono text-[10px] text-nex-gold">
        Resolve by · <span className="line-through text-slate-400">{fmtDay(m.resolve_change.from)}</span> → {fmtDay(m.resolve_change.to)}</div>}
      {m.body && <p className="text-[13px] text-nex-silver whitespace-pre-wrap">{m.body}</p>}
      {(m.files || []).map((f) => (
        <button key={f.id} type="button" onClick={() => openPdf(cardId, f)} data-testid={`comm-file-${f.id}`}
          className="mt-1.5 flex w-full items-center gap-2 px-2 py-1.5 rounded-sm border border-white/10 bg-black/30 text-left hover:border-nex-gold/50 transition-colors">
          <FileText className="h-4 w-4 shrink-0 text-red-300" /><span className="min-w-0 flex-1 truncate text-[12px] text-nex-silver">{f.name}</span><span className="text-[10px] text-nex-muted">{kb(f.size)}</span>
        </button>))}
    </div>
  </div>
);

const Thread = ({ card, onSent }) => {
  const me = useAuth().user?.id;
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState([]);
  const [due, setDue] = useState("");
  const changing = due && due !== card.resolve_by;
  const dueBad = changing && due < card.start_date;
  const pick = useRef(null);
  const end = useRef(null);
  const add = (list) => {
    const pdfs = [...list].filter((f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"));
    if (pdfs.length < list.length) toast.error("Only PDFs can be attached");
    const big = pdfs.filter((f) => f.size > MAX_MB * 1048576);
    if (big.length) toast.error(`${big.map((f) => f.name).join(", ")} is over ${MAX_MB} MB`);
    const next = [...files, ...pdfs.filter((f) => f.size <= MAX_MB * 1048576)];
    if (next.length > MAX_FILES) toast.error(`Up to ${MAX_FILES} PDFs per note`);
    setFiles(next.slice(0, MAX_FILES));
  };
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [card.messages.length]);
  const blocked = (!body.trim() && !files.length) || dueBad || (changing && !body.trim());
  const send = async () => {
    setBusy(true);
    try {
      if (files.length) {
        const form = new FormData();
        form.append("body", body);
        if (changing) form.append("resolve_by", due);
        files.forEach((f) => form.append("files", f));
        await schApi.upload(`/comm/cards/${card.id}/messages/files`, form);
      } else await schApi.post(`/comm/cards/${card.id}/messages`, { body, ...(changing ? { resolve_by: due } : {}) });
      if (changing) toast.success(`Resolve By moved to ${fmtDay(due)}`);
      setBody(""); setFiles([]); setDue(""); onSent();
    } catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <section data-testid="comm-thread" className="space-y-2">
      <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-gold">Thread · {card.messages.length}</p>
      <div className="space-y-2 max-h-[45vh] overflow-auto pr-1">
        {!card.messages.length && <p className="text-nex-muted text-[12px]">No messages yet — start the plan.</p>}
        {card.messages.map((m) => <Bubble key={m.id} m={m} mine={m.author?.id === me} cardId={card.id} />)}
        <div ref={end} />
      </div>
      {!card.archived && files.length > 0 && (
        <div className="flex flex-wrap gap-1.5" data-testid="comm-files-pending">
          {files.map((f, i) => (
            <span key={`${f.name}-${i}`} className="inline-flex items-center gap-1.5 max-w-[220px] px-2 py-1 rounded-sm border border-white/15 bg-black/30 text-[11px] text-nex-silver">
              <FileText className="h-3.5 w-3.5 shrink-0 text-red-300" /><span className="truncate">{f.name}</span><span className="text-nex-muted">{kb(f.size)}</span>
              <button type="button" onClick={() => setFiles(files.filter((_, j) => j !== i))} data-testid={`comm-file-remove-${i}`} aria-label={`Remove ${f.name}`} className="text-nex-muted hover:text-red-300"><X className="h-3 w-3" /></button>
            </span>))}
        </div>
      )}
      {!card.archived && (
        <div data-testid="comm-resolve-change" className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-[10px] uppercase tracking-[0.15em] text-nex-muted">Change resolve by (optional)</span>
          <input type="date" value={due} min={card.start_date} onChange={(e) => setDue(e.target.value)} data-testid="comm-resolve-input" className={`${inputCls} !w-auto py-1`} />
          {due && <button type="button" onClick={() => setDue("")} data-testid="comm-resolve-clear" className="font-mono text-[10px] uppercase text-nex-muted hover:text-red-300">Clear</button>}
          {changing && !dueBad && <span data-testid="comm-resolve-hint" className="text-[11px] text-amber-200">{body.trim() ? `Will move to ${fmtDay(due)} with this note` : "Write a note explaining the change"}</span>}
          {dueBad && <span className="text-[11px] text-red-300">Can't be before the Start Date</span>}
        </div>
      )}
      {!card.archived && (
        <div className="flex gap-2 items-end">
          <input ref={pick} type="file" accept="application/pdf,.pdf" multiple hidden data-testid="comm-file-input" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
          <button type="button" onClick={() => pick.current?.click()} disabled={busy || files.length >= MAX_FILES} data-testid="comm-attach-pdf" title={`Attach PDFs (up to ${MAX_FILES}, ${MAX_MB} MB each)`}
            className="p-2.5 border border-white/15 text-nex-muted rounded-sm hover:text-nex-gold hover:border-nex-gold/50 disabled:opacity-40 transition-colors"><Paperclip className="h-4 w-4" /></button>
          <textarea rows={2} value={body} onChange={(e) => setBody(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !blocked) send(); }}
            placeholder="Message the project team…" data-testid="comm-msg-input" className={inputCls} />
          <button type="button" onClick={send} disabled={busy || blocked} data-testid="comm-msg-send" className="p-2.5 bg-nex-gold text-black rounded-sm disabled:opacity-40 hover:brightness-110 transition"><Send className="h-4 w-4" /></button>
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
        {c.pmc && !c.archived && !c.finalized_at && <button type="button" onClick={() => setEditing(true)} data-testid="comm-card-edit" className=" inline-flex items-center gap-1 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-gold"><Pencil className="h-3 w-3" /> Edit</button>}
        {c.pmc && <button type="button" onClick={flip} data-testid={c.archived ? "comm-card-restore" : "comm-card-archive"} className={`${c.archived ? "ml-auto" : ""} inline-flex items-center gap-1 font-mono text-[10px] uppercase text-nex-muted hover:text-amber-200`} >
          {c.archived ? <><RotateCcw className="h-3 w-3" /> Restore</> : <><Archive className="h-3 w-3" /> Archive</>}</button>}
      </div>
      <div className="relative overflow-hidden bg-[rgba(17,26,46,0.75)] border border-white/[0.08] shadow-[0_8px_32px_0_rgba(0,0,0,0.37)] pt-4 pb-3 px-4">
        <span className="absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r from-cyan-400 to-teal-500" />
        <h3 data-testid="comm-card-title" className="font-serif text-lg font-bold text-slate-100 leading-tight">{c.title}{c.archived && <span className="ml-2 font-mono text-[10px] uppercase text-amber-200">archived</span>}</h3>
        {!c.dispatch_id && c.description && <p data-testid="comm-card-description" className="text-[13px] text-slate-400 whitespace-pre-wrap mt-1">{c.description}</p>}
        {c.dispatch_id && <p data-testid="comm-card-dispatch" className="mt-1 text-[11px] text-slate-500">Staff only · from Smart Dispatch{c.about_resident_name ? ` · about ${c.about_resident_name}` : ""} ·{" "}
          <button type="button" onClick={() => openDispatchPdf(c.dispatch_id)} data-testid="comm-card-dispatch-pdf" className="text-amber-300 hover:underline">source document (PDF)</button></p>}
        {c.dispatch_id && <NoteDraft c={c} onChanged={reload} />}
        <div className="mt-2"><CardDates c={c} onChanged={reload} /></div>
        <p data-testid="comm-card-members" className="border-t border-white/5 pt-2 mt-2 font-mono text-[10px] uppercase tracking-[0.14em] text-slate-500">Members · <span className="normal-case tracking-normal text-slate-300">{c.members.map((m) => m.name).join(", ")}</span></p>
      </div>
      <ActionItems card={c} onChanged={reload} />
      <Thread card={c} onSent={reload} />
    </div>
  );
}
