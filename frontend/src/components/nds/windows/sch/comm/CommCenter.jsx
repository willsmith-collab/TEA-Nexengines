import React, { useState } from "react";
import { Archive, ChevronRight, MessagesSquare, Plus, Search } from "lucide-react";
import { ROTATE, TONES } from "@/components/nds/TabCards";
import { schApi } from "@/lib/schApi";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { fmtDateTime } from "@/lib/residentApi";
import { inputCls } from "@/components/nds/windows/resident/ui";
import CardForm from "./CardForm";
import CardView from "./CardView";
import { CardDates } from "./CardDates";
import { useSchChanged } from "@/components/nds/windows/sch/SchWindows";

const Row = ({ c, i, onOpen, onChanged }) => {
  const t = TONES[ROTATE[i % ROTATE.length]];
  return (
    <div role="button" tabIndex={0} onClick={() => onOpen(c.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(c.id); } }} data-testid={`comm-card-${c.id}`}
      className="cursor-pointer nds-cap-tile relative overflow-hidden bg-[rgba(17,26,46,0.75)] border border-white/[0.08] shadow-[0_8px_32px_0_rgba(0,0,0,0.37)] text-left pt-4 pb-3 px-4 flex flex-col gap-2 hover:border-white/20 active:scale-[0.99] transition-[transform,border-color]">
      <span className={`absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r ${t.bar}`} />
      <div className="flex items-start justify-between gap-2">
        <div className={`w-8 h-8 grid place-items-center rounded-lg border border-slate-800 bg-navy-950 ${t.icon}`}><MessagesSquare className="w-3.5 h-3.5" strokeWidth={1.8} /></div>
        <div className="flex items-center gap-1.5">
          {c.unread > 0 && <span data-testid={`comm-card-unread-${c.id}`} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-nex-gold text-black font-mono text-[9px] font-bold uppercase tracking-[0.14em] shadow-[0_0_12px_rgba(212,175,55,0.55)] animate-pulse">
            <span className="w-1.5 h-1.5 rounded-full bg-black" />New message{c.unread > 1 ? ` · ${c.unread}` : ""}</span>}
          {c.archived ? <span className="font-mono text-[9px] uppercase tracking-[0.14em] text-amber-200 border border-amber-400/40 px-1.5 py-0.5 rounded-sm">Archived</span> : <ChevronRight className="h-4 w-4 text-slate-500" />}
        </div>
      </div>
      <div className="font-serif text-[0.95rem] font-bold text-slate-100 leading-tight">{c.title}</div>
      {c.description && <p className="text-xs text-slate-400 leading-snug line-clamp-2">{c.description}</p>}
      <CardDates c={c} onChanged={onChanged} />
      <div className="mt-auto border-t border-white/5 pt-2 flex items-baseline gap-2 min-w-0">
        <span className="font-mono text-sm text-slate-100 shrink-0">{c.open_items}</span>
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-slate-500 truncate">open item{c.open_items === 1 ? "" : "s"} · {c.member_ids.length} member{c.member_ids.length === 1 ? "" : "s"} · {c.archived ? `archived ${fmtDateTime(c.archived_at)}` : fmtDateTime(c.last_activity_at)}</span>
      </div>
    </div>
  );
};

/** Scheduler · Communications: project cards only their members can see. */
export default function CommCenter({ initialCardId }) {
  const [open, setOpen] = useState(initialCardId || null);
  const [creating, setCreating] = useState(false);
  const [archived, setArchived] = useState(false);
  const [q, setQ] = useState("");
  const [list, reload] = useLoad(() => schApi.get("/comm/cards", { archived, ...(q.trim() ? { q: q.trim() } : {}) }), [archived, q]);
  useSchChanged(reload);
  if (open) return <CardView id={open} onBack={() => { setOpen(null); reload(); }} />;
  if (creating) return <CardForm onClose={() => setCreating(false)} onSaved={(c) => { setCreating(false); setOpen(c.id); }} />;
  const pmc = list.data?.pmc;
  return (
    <div data-testid="comm-center" className="p-5 space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm text-white font-semibold mr-auto">Communications</h3>
        <div className="inline-flex border border-white/10 rounded-sm overflow-hidden">
          {[[false, "Active"], [true, "Archived"]].map(([a, l]) => (
            <button key={l} type="button" onClick={() => setArchived(a)} aria-pressed={archived === a} data-testid={`comm-tab-${l.toLowerCase()}`}
              className={`px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.15em] ${archived === a ? "bg-nex-gold text-black" : "text-nex-muted hover:text-white"}`}>{a && <Archive className="inline h-3 w-3 mr-1" />}{l}</button>
          ))}
        </div>
        {pmc && <button type="button" onClick={() => setCreating(true)} data-testid="comm-new-card" className="inline-flex items-center gap-1 px-3 py-1 bg-nex-gold text-black font-mono text-[10px] uppercase tracking-[0.15em] rounded-sm hover:brightness-110 transition"><Plus className="h-3 w-3" /> New project card</button>}
      </div>
      <div className="relative">
        <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-nex-muted" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={archived ? "Search archived projects and their threads…" : "Search projects…"} data-testid="comm-search" className={`${inputCls} pl-8`} />
      </div>
      {list.error ? <ErrorBox testid="comm-error" error={list.error} onRetry={reload} />
        : !list.data ? <Loading testid="comm-loading" />
        : !list.data.cards.length ? <p data-testid="comm-empty" className="text-nex-muted py-6 text-center">{archived ? "No archived projects." : pmc ? "No active projects yet — create the first card." : "You're not on any active project yet."}</p>
        : <div className="grid grid-cols-1 md:grid-cols-2 gap-3">{list.data.cards.map((c, i) => <Row key={c.id} c={c} i={i} onOpen={setOpen} onChanged={reload} />)}</div>}
    </div>
  );
}
