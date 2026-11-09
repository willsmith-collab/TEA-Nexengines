import React, { useState } from "react";
import { Archive, Plus, Search } from "lucide-react";
import { schApi } from "@/lib/schApi";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { fmtDateTime } from "@/lib/residentApi";
import { inputCls } from "@/components/nds/windows/resident/ui";
import CardForm from "./CardForm";
import CardView from "./CardView";
import { useSchChanged } from "@/components/nds/windows/sch/SchWindows";

const Row = ({ c, onOpen }) => (
  <button type="button" onClick={() => onOpen(c.id)} data-testid={`comm-card-${c.id}`}
    className="w-full text-left p-3 border border-white/10 rounded-sm hover:border-nex-gold/50 hover:bg-white/[0.02] transition-colors space-y-1">
    <div className="flex items-center gap-2">
      <span className="text-sm text-white truncate">{c.title}</span>
      {c.unread > 0 && <span data-testid={`comm-card-unread-${c.id}`} className="ml-auto shrink-0 px-1.5 rounded-full bg-nex-gold text-black font-mono text-[10px]">{c.unread}</span>}
    </div>
    {c.description && <p className="text-[12px] text-nex-muted line-clamp-2">{c.description}</p>}
    <p className="font-mono text-[10px] text-nex-muted">{c.member_ids.length} member{c.member_ids.length === 1 ? "" : "s"} · {c.open_items} open action item{c.open_items === 1 ? "" : "s"} · {c.archived ? `archived ${fmtDateTime(c.archived_at)}` : `active ${fmtDateTime(c.last_activity_at)}`}</p>
  </button>
);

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
        : <div className="space-y-2">{list.data.cards.map((c) => <Row key={c.id} c={c} onOpen={setOpen} />)}</div>}
    </div>
  );
}
