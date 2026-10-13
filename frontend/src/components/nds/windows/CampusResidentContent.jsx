import React, { useEffect, useState } from "react";
import { Loader2, Search, User2, Database, WifiOff, RotateCw, ArrowRight } from "lucide-react";
import { reApi, errMsg } from "@/lib/residentApi";
import ResidentDetail from "@/components/nds/windows/resident/ResidentDetail";

const fullName = (r) => `${r.first_name} ${r.last_name}`;
const byName = (a, b) => fullName(a).localeCompare(fullName(b));
const byIntake = (a, b) => String(a.intake_date || "").localeCompare(String(b.intake_date || ""));
const SORTS = {
  name_asc: { label: "Name A–Z", fn: byName },
  name_desc: { label: "Name Z–A", fn: (a, b) => byName(b, a) },
  intake_new: { label: "Newest intake", fn: (a, b) => byIntake(b, a) },
  intake_old: { label: "Oldest intake", fn: byIntake },
  phase: { label: "Phase", fn: (a, b) => String(a.current_phase).localeCompare(String(b.current_phase)) || byName(a, b) },
};
const VIEWS = [["active", "Active"], ["archived", "Archived"], ["all", "All"]];

function usePersisted(key, initial) {
  const [val, setVal] = useState(() => {
    try { return localStorage.getItem(key) || initial; } catch { return initial; }
  });
  const set = (v) => { setVal(v); try { localStorage.setItem(key, v); } catch { /* storage unavailable */ } };
  return [val, set];
}

export function OfflineNotice({ error, onRetry }) {
  return (
    <div data-testid="campus-residents-error" className="flex-1 flex items-center justify-center p-8">
      <div className="max-w-sm text-center">
        <div className="mx-auto h-12 w-12 rounded-full grid place-items-center bg-red-500/10 border border-red-400/40 mb-4">
          <WifiOff className="h-5 w-5 text-red-300" />
        </div>
        <p data-testid="campus-residents-error-message" className="text-nex-silver/80 text-sm leading-relaxed">{error.message}</p>
        <button type="button" onClick={onRetry} data-testid="campus-residents-retry"
          className="mt-5 inline-flex items-center gap-2 px-4 py-2 border border-nex-gold/50 hover:bg-nex-gold/10 text-nex-gold font-mono text-[10px] tracking-[0.22em] uppercase rounded-sm transition-colors">
          <RotateCw className="h-3.5 w-3.5" /> Retry
        </button>
      </div>
    </div>
  );
}

function RosterControls({ view, setView, sort, setSort, counts }) {
  return (
    <div data-testid="campus-residents-controls" className="px-5 py-2.5 border-b border-white/10 flex flex-wrap items-center gap-2">
      {VIEWS.map(([id, label]) => (
        <button key={id} type="button" onClick={() => setView(id)} data-testid={`campus-residents-filter-${id}`} aria-pressed={view === id}
          className={`px-3 py-1 rounded-full border font-mono text-[10px] tracking-[0.18em] uppercase transition-colors ${
            view === id ? "border-nex-gold bg-nex-gold/15 text-nex-gold" : "border-white/10 text-nex-muted hover:text-nex-silver hover:border-white/30"}`}>
          {label} · {counts[id]}
        </button>
      ))}
      <select value={sort} onChange={(e) => setSort(e.target.value)} data-testid="campus-residents-sort" aria-label="Sort residents"
        className="ml-auto bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none text-nex-silver font-mono text-[11px] px-2 py-1 rounded-sm">
        {Object.entries(SORTS).map(([id, s]) => <option key={id} value={id}>{s.label}</option>)}
      </select>
    </div>
  );
}

function ResidentRow({ r, onOpen }) {
  return (
    <li>
      <button type="button" onClick={() => onOpen(r.id)} data-testid={`campus-resident-row-${r.id}`}
        className="w-full text-left px-5 py-3 flex items-center gap-4 hover:bg-nex-gold/5 transition-colors">
        <div className="h-9 w-9 rounded-full grid place-items-center bg-nex-gold/15 text-nex-gold"><User2 className="h-4 w-4" /></div>
        <div className="flex-1 min-w-0">
          <div className="text-nex-silver font-medium truncate">{fullName(r)}{r.preferred_name ? ` “${r.preferred_name}”` : ""}</div>
          <div className="font-mono text-[10px] tracking-[0.14em] uppercase text-nex-muted truncate">{r.housing_label || "No housing"}</div>
        </div>
        <span className="hidden sm:inline-flex px-2 py-0.5 rounded-full border border-white/15 font-mono text-[9px] tracking-[0.2em] uppercase text-nex-muted">Phase {r.current_phase}</span>
        <span className={`hidden sm:inline-flex px-2 py-0.5 rounded-full border font-mono text-[9px] tracking-[0.2em] uppercase ${
          r.status === "active" ? "border-emerald-400/40 text-emerald-300" : "border-white/15 text-nex-muted"}`}>{r.status}</span>
        <ArrowRight className="h-3.5 w-3.5 text-nex-muted" />
      </button>
    </li>
  );
}

export default function CampusResidentContent() {
  const [state, setState] = useState({ loading: true, rows: [], error: null });
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(null);
  const [view, setView] = usePersisted("tea_re_view", "active");
  const [sort, setSort] = usePersisted("tea_re_sort", "name_asc");

  useEffect(() => {
    let alive = true;
    reApi.get("/residents", { status: "all" })
      .then((d) => alive && setState({ loading: false, rows: d.residents, error: null }))
      .catch((e) => alive && setState({ loading: false, rows: [], error: { message: errMsg(e) } }));
    return () => { alive = false; };
  }, [attempt]);

  if (selected) {
    return <ResidentDetail residentId={selected} onBack={() => { setSelected(null); setAttempt((n) => n + 1); }} />;
  }

  const counts = { all: state.rows.length, active: state.rows.filter((r) => r.status === "active").length };
  counts.archived = counts.all - counts.active;
  const q = query.toLowerCase();
  const rows = state.rows
    .filter((r) => view === "all" || r.status === view)
    .filter((r) => !q || `${fullName(r)} ${r.preferred_name || ""} ${r.housing_label || ""}`.toLowerCase().includes(q))
    .sort((SORTS[sort] || SORTS.name_asc).fn);

  return (
    <div data-testid="campus-residents-content" className="flex flex-col h-full" style={{ minHeight: "460px" }}>
      <div className="px-5 pt-4 pb-3 border-b border-white/10 flex items-center gap-3">
        <div className="relative flex-1">
          <Search className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-nex-muted" />
          <input data-testid="campus-residents-search" type="search" placeholder="Search name or housing…" value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none text-nex-silver font-mono text-sm rounded-sm" />
        </div>
        <div data-testid="campus-residents-source" className="flex items-center gap-1.5 px-2.5 py-1.5 border border-white/10 rounded-sm">
          <Database className="h-3 w-3 text-nex-gold" />
          <span className="font-mono text-[9px] tracking-[0.22em] uppercase text-nex-muted">Resident Engine</span>
        </div>
        <span data-testid="campus-residents-count" className="font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold">{rows.length}</span>
      </div>
      {!state.error && !state.loading && <RosterControls view={view} setView={setView} sort={sort} setSort={setSort} counts={counts} />}
      {state.loading ? (
        <div className="flex-1 flex items-center justify-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Loading residents…</div>
      ) : state.error ? (
        <OfflineNotice error={state.error} onRetry={() => setAttempt((n) => n + 1)} />
      ) : !rows.length ? (
        <div data-testid="campus-residents-empty" className="flex-1 flex items-center justify-center text-nex-muted text-sm">No residents match.</div>
      ) : (
        <ul className="flex-1 overflow-y-auto divide-y divide-white/5">
          {rows.map((r) => <ResidentRow key={r.id} r={r} onOpen={setSelected} />)}
        </ul>
      )}
    </div>
  );
}
