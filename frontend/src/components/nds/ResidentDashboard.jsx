import React, { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, ChevronRight } from "lucide-react";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { OpenResidentButton } from "@/components/nds/OpenResidentButton";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { reApi } from "@/lib/residentApi";

const usd = (n) => `$${Math.round(n || 0).toLocaleString()}`;
const ENGINE_TONE = { Pillars: "text-violet-300", Finance: "text-emerald-300", Schedule: "text-sky-300", Campus: "text-amber-300" };

function Stat({ label, value, tone = "text-nex-silver", testid }) {
  return <div className="nds-card px-4 py-3" data-testid={testid}><div className="nds-label-dim">{label}</div><div className={`mt-1 text-xl font-serif ${tone}`}>{value}</div></div>;
}

function PillCard({ c, onOpen }) {
  const total = c.need_count + c.done_count || 1;
  return (
    <button type="button" onClick={onOpen} data-testid={`rd-card-${c.key}`} className="nds-card h-full flex flex-col text-left p-3 hover:border-nex-gold/50 transition-colors">
      <div className="flex items-start justify-between gap-2"><span className="text-sm text-nex-silver font-medium leading-tight">{c.label}</span><ChevronRight className="h-4 w-4 opacity-40 shrink-0" /></div>
      <div className="mt-auto pt-2 flex items-baseline gap-2">
        <span data-testid={`rd-need-${c.key}`} className={`text-2xl font-serif ${c.need_count ? "text-red-300" : "text-emerald-300"}`}>{c.need_count}</span>
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-nex-muted">need action</span>
        <span data-testid={`rd-done-${c.key}`} className="ml-auto font-mono text-[10px] text-emerald-300/80">{c.done_count} done</span>
      </div>
      <div className="mt-2 h-1 rounded-full bg-emerald-400/30 overflow-hidden"><div className="h-full bg-red-400/80" style={{ width: `${(c.need_count / total) * 100}%` }} /></div>
      {c.owed != null && <div className="mt-1.5 font-mono text-[10px] text-red-200" data-testid="rd-rent-owed">{usd(c.owed)} owed</div>}
    </button>
  );
}

function CardSheet({ c, onClose }) {
  const [tab, setTab] = useState("need");
  const { openWindow } = useFloatingWindows();
  useEffect(() => setTab("need"), [c?.key]);
  const list = c ? c[tab] : [];
  return (
    <Sheet open={!!c} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="bg-[#0b0f1f] text-slate-100 border-white/10 w-full sm:max-w-lg overflow-y-auto" data-testid="rd-sheet">
        {c && <>
          <SheetHeader><SheetTitle className="text-slate-100 font-serif">{c.label}</SheetTitle>
            <SheetDescription className="text-slate-400">{c.engine} Engine · {c.need_count} need action · {c.done_count} done</SheetDescription></SheetHeader>
          <div className="mt-4 flex items-center gap-2">
            {["need", "done"].map((k) => <button key={k} type="button" onClick={() => setTab(k)} data-testid={`rd-tab-${k}`} aria-pressed={tab === k}
              className={`px-3 py-1 rounded-full border font-mono text-[10px] uppercase tracking-[0.16em] ${tab === k ? "border-nex-gold text-nex-gold" : "border-white/15 text-slate-400"}`}>{k === "need" ? `Need action · ${c.need_count}` : `Done · ${c.done_count}`}</button>)}
            <button type="button" onClick={() => { openWindow(c.window, {}); onClose(); }} data-testid="rd-go-engine"
              className="ml-auto inline-flex items-center gap-1 px-3 py-1 border border-sky-400/50 text-sky-200 rounded-sm font-mono text-[10px] uppercase tracking-[0.16em]">Go to {c.engine} <ArrowUpRight className="h-3 w-3" /></button>
          </div>
          <ul className="mt-3 divide-y divide-white/10">
            {list.map((p) => (
              <li key={p.id} className="py-2.5 flex items-start gap-3" data-testid={`rd-person-${p.id}`}>
                <div className="flex-1 min-w-0"><div className="font-medium truncate">{p.name}</div><div className={`text-xs ${tab === "need" ? "text-red-200/80" : "text-slate-400"}`}>{p.text}</div>
                  {tab === "need" && <div className="text-[10px] text-slate-500">Needs Help score {p.score}</div>}</div>
                <OpenResidentButton residentId={p.id} name={p.name} onOpened={onClose} />
              </li>
            ))}
            {!list.length && <li className="py-6 text-sm text-slate-400" data-testid="rd-empty">{tab === "need" ? "Nobody needs action here." : "Nobody is done yet."}</li>}
          </ul>
        </>}
      </SheetContent>
    </Sheet>
  );
}

/** Tier 3: the Sanctuary Dashboard pills totaled for every active resident, grouped by the engine you'd work out of. */
export default function ResidentDashboard() {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(null);
  const load = useCallback(() => reApi.get("/resident-dashboard").then(setD).catch(() => setD({ error: true })), []);
  useEffect(() => { load(); }, [load]);
  if (!d) return <div className="nds-card p-8 text-center font-mono text-sm" data-testid="rd-loading">Loading resident dashboard…</div>;
  if (d.error) return <div className="nds-card p-8 text-center font-mono text-sm text-red-300" data-testid="rd-error">Couldn't load the resident dashboard.</div>;
  return (
    <section data-testid="resident-dashboard" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">// RESIDENT DASHBOARD · EVERY RESIDENT AT A GLANCE</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">Who needs what — and which engine to work it in.</h2>
        <button type="button" onClick={load} data-testid="rd-refresh" className="self-start font-mono text-[10px] uppercase tracking-[0.2em] text-nex-gold hover:underline">Refresh counts</button>
        <p className="text-sm text-nex-muted max-w-3xl">Every Sanctuary Dashboard pill, totaled across all active residents. Red counts need action; tap a card to see who, open their file, or jump straight to the engine that fixes it.</p>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="rd-summary">
        <Stat label="Active residents" value={d.active} testid="rd-sum-active" />
        <Stat label="All clear" value={d.all_clear} tone="text-emerald-300" testid="rd-sum-clear" />
        <Stat label="Need 1–2 things" value={d.need_some} tone="text-amber-300" testid="rd-sum-some" />
        <Stat label="Need 3+ things · start here" value={d.need_many} tone="text-red-300" testid="rd-sum-many" />
      </div>
      {d.engines.map((e) => (
        <div key={e} className="space-y-2" data-testid={`rd-engine-${e.toLowerCase()}`}>
          <div className={`font-mono text-[11px] tracking-[0.22em] uppercase ${ENGINE_TONE[e]}`}>{e} Engine</div>
          <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
            {d.cards.filter((c) => c.engine === e).map((c) => <PillCard key={c.key} c={c} onOpen={() => setOpen(c)} />)}
          </div>
        </div>
      ))}
      <CardSheet c={open} onClose={() => { setOpen(null); load(); }} />
    </section>
  );
}
