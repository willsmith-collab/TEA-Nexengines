import React, { useCallback, useEffect, useState } from "react";
import { Heart, GraduationCap, BookOpen, Home, ArrowUpRight, AlertTriangle, RotateCw, Loader2 } from "lucide-react";
import { reApi, errMsg, pretty } from "@/lib/residentApi";
import { useFloatingWindows } from "@/lib/floatingWindows";

const ICONS = { Heart, GraduationCap, BookOpen, Home };
const TABS = [["assigned", "Assigned"], ["review", "Review"], ["not_assigned", "Not assigned"]];
const dot = (hex) => (hex === "#0A0612" ? "#9b8cff" : hex);

function ResidentRow({ row, tab, onOpen, pid }) {
  const overdue = row.homework_status === "overdue";
  return (
    <li>
      <button type="button" onClick={() => onOpen(row)} data-testid={`pillar-board-row-${pid}-${row.resident_id}`}
        className="w-full flex items-center gap-3 px-3 py-2 text-left hover:bg-white/5 transition-colors">
        <span className="flex-1 min-w-0 truncate text-sm text-nex-silver">{row.resident_name}</span>
        <span className="font-mono text-[10px] text-nex-muted">Wk {tab === "not_assigned" ? row.next_week : row.program_week}</span>
        {tab !== "not_assigned" && (
          <span className={`font-mono text-[9px] tracking-[0.16em] uppercase px-2 py-0.5 rounded-full border ${
            overdue ? "border-red-400/50 text-red-300" : tab === "review" ? "border-nex-gold/50 text-nex-gold" : "border-white/15 text-nex-muted"}`}>
            {pretty(overdue ? "overdue" : row.homework_status || row.status)}
          </span>
        )}
        {row.urgent && <AlertTriangle className="h-3.5 w-3.5 text-red-300" aria-label="Urgent" />}
        <span data-testid={`pillar-board-open-${pid}-${row.resident_id}`}
          className="inline-flex items-center gap-1 font-mono text-[9px] tracking-[0.18em] uppercase text-nex-gold">
          {tab === "not_assigned" ? "Assign" : "Open"} <ArrowUpRight className="h-3 w-3" />
        </span>
      </button>
    </li>
  );
}

function PillarCard({ item, onOpen }) {
  const { pillar: p, counts } = item;
  const [tab, setTab] = useState("assigned");
  const Icon = ICONS[p.icon_key] || Heart;
  const rows = item[tab];
  return (
    <section data-testid={`pillar-card-${p.id}`} className="flex flex-col border border-white/10 rounded-sm bg-white/[0.02] overflow-hidden">
      <div className="h-1" style={{ background: dot(p.color_hex) }} />
      <div className="p-4 space-y-3">
        <div className="flex items-start gap-3">
          <div className="h-10 w-10 shrink-0 rounded-full grid place-items-center border border-white/15" style={{ color: dot(p.color_hex) }}>
            <Icon className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h3 data-testid={`pillar-card-name-${p.id}`} className="text-nex-silver font-semibold leading-tight">{p.name}</h3>
            <p className="text-xs text-nex-muted mt-1 leading-snug">{p.subtitle}</p>
          </div>
        </div>
        <div className="grid grid-cols-4 gap-1.5 text-center">
          {[["total", "Total"], ["pending", "Pending"], ["resident_submitted", "Submitted"], ["staff_assessed", "Assessed"]].map(([k, l]) => (
            <div key={k} className="py-2 border border-white/5 rounded-sm">
              <div data-testid={`pillar-card-count-${p.id}-${k}`} className="font-mono text-lg text-nex-gold">{counts[k]}</div>
              <div className="font-mono text-[8px] tracking-[0.16em] uppercase text-nex-muted">{l}</div>
            </div>
          ))}
        </div>
        <div role="tablist" className="flex border-b border-white/10">
          {TABS.map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
              data-testid={`pillar-card-tab-${p.id}-${id}`}
              className={`flex-1 py-1.5 font-mono text-[9px] tracking-[0.16em] uppercase border-b-2 -mb-px transition-colors ${
                tab === id ? "border-nex-gold text-nex-gold" : "border-transparent text-nex-muted hover:text-nex-silver"}`}>
              {label} · {item[id].length}
            </button>
          ))}
        </div>
      </div>
      <ul data-testid={`pillar-card-list-${p.id}`} className="flex-1 max-h-72 overflow-y-auto divide-y divide-white/5 border-t border-white/5">
        {rows.length ? rows.map((row) => <ResidentRow key={row.resident_id + (row.assignment_id || "")} row={row} tab={tab} pid={p.id} onOpen={(r) => onOpen(r, p)} />)
          : <li data-testid={`pillar-card-empty-${p.id}`} className="px-3 py-6 text-center text-xs text-nex-muted">
              {tab === "review" ? "Nothing waiting for review." : tab === "assigned" ? "No open tasks." : "Every resident has a task."}
            </li>}
      </ul>
    </section>
  );
}

export default function PillarBoard() {
  const { openWindow } = useFloatingWindows();
  const [board, setBoard] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => reApi.get("/pillar-board").then((d) => { setBoard(d.board); setError(null); })
    .catch((e) => setError(errMsg(e))), []);
  useEffect(() => {
    load();
    window.addEventListener("pillar-board:refresh", load);
    return () => window.removeEventListener("pillar-board:refresh", load);
  }, [load]);
  const open = (row, p) => openWindow("pillar_resident", {
    residentId: row.resident_id, pillarId: p.id, title: row.resident_name, description: `${p.name} · assignments`,
  });
  return (
    <div data-testid="pillar-board" className="space-y-3">
      <div className="flex justify-end">
        <button type="button" onClick={load} data-testid="pillar-board-refresh"
          className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted hover:text-nex-gold">
          <RotateCw className="h-3 w-3" /> Refresh
        </button>
      </div>
      {error ? <p data-testid="pillar-board-error" className="text-red-300 text-sm">{error}</p>
        : !board ? <div className="flex items-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Loading pillars…</div>
        : <div className="grid grid-cols-1 md:grid-cols-2 2xl:grid-cols-4 gap-4">{board.map((item) => <PillarCard key={item.pillar.id} item={item} onOpen={open} />)}</div>}
    </div>
  );
}
