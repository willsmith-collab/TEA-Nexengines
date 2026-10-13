/**
 * CampusResidentContent — floating-window body for the Campus Resident tile.
 * Lists every resident from /api/admin/residents and lets the operator tap
 * any row to open an inline detail dossier.
 */
import React, { useEffect, useState } from "react";
import axios from "axios";
import { Loader2, Search, ArrowLeft, User2, Bed, Calendar, Hash, Flag, Database, WifiOff, RotateCw } from "lucide-react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const authHeader = () => {
  try {
    const t = localStorage.getItem("nex_token");
    return t ? { Authorization: `Bearer ${t}` } : {};
  } catch {
    return {};
  }
};

const byName = (a, b) => (a.name || "").localeCompare(b.name || "");
const byIntake = (a, b) => String(a.intake_date || "").localeCompare(String(b.intake_date || ""));
const SORTS = {
  name_asc: { label: "Name A–Z", fn: byName },
  name_desc: { label: "Name Z–A", fn: (a, b) => byName(b, a) },
  intake_new: { label: "Newest intake", fn: (a, b) => byIntake(b, a) },
  intake_old: { label: "Oldest intake", fn: byIntake },
  status: { label: "Status", fn: (a, b) => String(a.status || "").localeCompare(String(b.status || "")) || byName(a, b) },
};
const VIEWS = [["active", "Active"], ["inactive", "Inactive"], ["all", "All"]];

function usePersisted(key, initial) {
  const [val, setVal] = useState(() => {
    try { return localStorage.getItem(key) || initial; } catch { return initial; }
  });
  const set = (v) => { setVal(v); try { localStorage.setItem(key, v); } catch { /* storage unavailable */ } };
  return [val, set];
}

function RosterControls({ view, setView, sort, setSort, counts }) {
  return (
    <div data-testid="campus-residents-controls" className="px-5 py-2.5 border-b border-white/10 flex flex-wrap items-center gap-2">
      {VIEWS.map(([id, label]) => (
        <button
          key={id}
          type="button"
          onClick={() => setView(id)}
          data-testid={`campus-residents-filter-${id}`}
          aria-pressed={view === id}
          className={`px-3 py-1 rounded-full border font-mono text-[10px] tracking-[0.18em] uppercase transition-colors ${
            view === id ? "border-nex-gold bg-nex-gold/15 text-nex-gold" : "border-white/10 text-nex-muted hover:text-nex-silver hover:border-white/30"
          }`}
        >
          {label} · {counts[id]}
        </button>
      ))}
      <select
        value={sort}
        onChange={(e) => setSort(e.target.value)}
        data-testid="campus-residents-sort"
        aria-label="Sort residents"
        className="ml-auto bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none text-nex-silver font-mono text-[11px] px-2 py-1 rounded-sm"
      >
        {Object.entries(SORTS).map(([id, s]) => <option key={id} value={id}>{s.label}</option>)}
      </select>
    </div>
  );
}

export default function CampusResidentContent() {
  const [state, setState] = useState({ loading: true, rows: [], source: "", error: null });
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(null);

  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true }));
    axios.get(`${API}/admin/residents`, { headers: authHeader() })
      .then(({ data }) => {
        if (!alive) return;
        setState({ loading: false, rows: data.residents || [], source: data.source, via: data.connection?.via, error: null });
      })
      .catch((e) => {
        if (!alive) return;
        const d = e.response?.data?.detail;
        const error = typeof d === "object" && d ? d : { message: d || "Failed to load residents" };
        setState({ loading: false, rows: [], source: "offline", error });
      });
    return () => { alive = false; };
  }, [attempt]);

  const [view, setView] = usePersisted("tea_residents_view", "active");
  const [sort, setSort] = usePersisted("tea_residents_sort", "name_asc");
  const isActive = (r) => String(r.status || "").toLowerCase() === "active";
  const counts = { active: state.rows.filter(isActive).length, all: state.rows.length };
  counts.inactive = counts.all - counts.active;

  const filtered = state.rows.filter((r) => {
    if (view === "active" && !isActive(r)) return false;
    if (view === "inactive" && isActive(r)) return false;
    if (!query) return true;
    const q = query.toLowerCase();
    return (r.name || "").toLowerCase().includes(q)
        || (r.resident_id || "").toLowerCase().includes(q)
        || (r.status || "").toLowerCase().includes(q);
  }).sort(SORTS[sort]?.fn || SORTS.name_asc.fn);

  if (selected) {
    return <ResidentDetail resident={selected} onBack={() => setSelected(null)} />;
  }

  return (
    <div data-testid="campus-residents-content" className="flex flex-col h-full" style={{ minHeight: "420px" }}>
      <div className="px-5 pt-4 pb-3 border-b border-white/10 flex items-center gap-3">
        <div className="relative flex-1">
          <Search className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-nex-muted" />
          <input
            data-testid="campus-residents-search"
            type="search"
            placeholder="Search name, ID or status..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none text-nex-silver font-mono text-sm rounded-sm"
          />
        </div>
        <div data-testid="campus-residents-source" className="flex items-center gap-1.5 px-2.5 py-1.5 border border-white/10 rounded-sm">
          <Database className="h-3 w-3 text-nex-gold" />
          <span className="font-mono text-[9px] tracking-[0.22em] uppercase text-nex-muted">
            {state.source === "hoh2life" ? (state.via === "local_snapshot" ? "hoh2life · snapshot" : "hoh2life · live") : state.source === "offline" ? "hoh2life · offline" : "not connected"}
          </span>
        </div>
        <span data-testid="campus-residents-count" className="font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold">{filtered.length}</span>
      </div>
      {state.source === "hoh2life" && (
        <RosterControls view={view} setView={setView} sort={sort} setSort={setSort} counts={counts} />
      )}

      {state.loading ? (
        <div className="flex-1 flex items-center justify-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Loading residents...</div>
      ) : state.error ? (
        <OfflineNotice error={state.error} onRetry={() => setAttempt((n) => n + 1)} />
      ) : state.source === "awaiting_connection" ? (
        <div data-testid="campus-residents-awaiting" className="flex-1 flex items-center justify-center p-8">
          <div className="max-w-md text-center">
            <div className="mx-auto h-12 w-12 rounded-full grid place-items-center bg-nex-gold/10 border border-nex-gold/40 mb-4">
              <Database className="h-5 w-5 text-nex-gold" />
            </div>
            <div className="font-mono text-[10px] tracking-[0.26em] uppercase text-nex-gold mb-2">// Awaiting Hoh2Life Connection</div>
            <h3 className="text-nex-silver text-lg font-semibold mb-2">No live source wired yet.</h3>
            <p className="text-nex-muted text-sm leading-relaxed">
              This card reads <strong className="text-nex-silver">read-only</strong> from the deployed hoh2life resident database.
              Open <span className="font-mono text-nex-gold">Manage Publishes → Database</span> on this job, copy the production
              Mongo URL, and set it as <code className="text-nex-gold">HOH2_MONGO_URL</code> in <code className="text-nex-gold">backend/.env</code>.
              The roster will populate automatically on the next backend restart.
            </p>
          </div>
        </div>
      ) : filtered.length === 0 ? (
        <div className="flex-1 flex items-center justify-center text-nex-muted text-sm">No residents match your search.</div>
      ) : (
        <ul className="flex-1 overflow-y-auto divide-y divide-white/5">
          {filtered.map((r, i) => (
            <li key={r.resident_id || i}>
              <button
                type="button"
                onClick={() => setSelected(r)}
                data-testid={`campus-resident-row-${r.resident_id || i}`}
                className="w-full text-left px-5 py-3 flex items-center gap-4 hover:bg-nex-gold/5 transition-colors"
              >
                <div className="h-9 w-9 rounded-full grid place-items-center bg-nex-gold/15 text-nex-gold">
                  <User2 className="h-4 w-4" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-nex-silver font-medium truncate">{r.name}</div>
                  <div className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">{r.resident_id}</div>
                </div>
                <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full border border-nex-gold/30 bg-nex-gold/5 font-mono text-[9px] tracking-[0.2em] uppercase text-nex-gold">{r.status}</span>
                <ArrowLeft className="h-3.5 w-3.5 rotate-180 text-nex-muted" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ResidentDetail({ resident, onBack }) {
  return (
    <div data-testid={`campus-resident-detail-${resident.resident_id}`} className="flex flex-col h-full" style={{ minHeight: "420px" }}>
      <div className="px-5 pt-4 pb-3 border-b border-white/10 flex items-center gap-3">
        <button type="button" onClick={onBack} className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold hover:text-nex-goldbright" data-testid="campus-resident-back">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to roster
        </button>
      </div>

      <div className="p-6 flex-1 overflow-y-auto space-y-6">
        <header className="flex items-start gap-4">
          <div className="h-14 w-14 rounded-full grid place-items-center bg-nex-gold/15 text-nex-gold border border-nex-gold/40">
            <User2 className="h-6 w-6" />
          </div>
          <div className="flex-1">
            <h3 className="text-xl font-bold text-nex-silver">{resident.name}</h3>
            <div className="font-mono text-[10px] tracking-[0.22em] uppercase text-nex-muted mt-1">{resident.resident_id}</div>
            <span className="mt-2 inline-flex items-center px-2.5 py-1 rounded-full border border-nex-gold/40 bg-nex-gold/10 font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">
              {resident.status}
            </span>
          </div>
        </header>

        <dl className="grid sm:grid-cols-2 gap-4">
          <Field icon={Hash}     label="Resident ID"  value={resident.resident_id} />
          <Field icon={Flag}     label="Track"        value={resident.phase} />
          <Field icon={Bed}      label="Bed"          value={resident.bed} />
          <Field icon={Calendar} label="Intake Date"  value={resident.intake_date ? String(resident.intake_date).slice(0, 10) : null} />
        </dl>

        <div className="pt-4 border-t border-white/10">
          <div className="font-mono text-[9px] tracking-[0.26em] uppercase text-nex-muted mb-2">// Dossier · placeholder</div>
          <p className="text-nex-silver/70 text-sm leading-relaxed">
            Case notes, pillar check-in history, employer placement log, and compliance events will stream here once the hoh2life production DB is wired in.
            Set <code className="text-nex-gold">HOH2_MONGO_URL</code> in backend/.env to activate the live source.
          </p>
        </div>
      </div>
    </div>
  );
}

export function OfflineNotice({ error, onRetry }) {
  return (
    <div data-testid="campus-residents-error" className="flex-1 flex items-center justify-center p-8">
      <div className="max-w-sm text-center">
        <div className="mx-auto h-12 w-12 rounded-full grid place-items-center bg-red-500/10 border border-red-400/40 mb-4">
          <WifiOff className="h-5 w-5 text-red-300" />
        </div>
        <div className="font-mono text-[10px] tracking-[0.26em] uppercase text-red-300 mb-2">// Live link unavailable</div>
        <p data-testid="campus-residents-error-message" className="text-nex-silver/80 text-sm leading-relaxed">{error.message}</p>
        {error.egress_ip && (
          <p className="mt-2 font-mono text-[10px] tracking-[0.18em] uppercase text-nex-muted">Server IP · {error.egress_ip}</p>
        )}
        <button
          type="button"
          onClick={onRetry}
          data-testid="campus-residents-retry"
          className="mt-5 inline-flex items-center gap-2 px-4 py-2 border border-nex-gold/50 hover:bg-nex-gold/10 text-nex-gold font-mono text-[10px] tracking-[0.22em] uppercase rounded-sm transition-colors"
        >
          <RotateCw className="h-3.5 w-3.5" /> Retry
        </button>
        {error.technical && (
          <details className="mt-4 text-left">
            <summary data-testid="campus-residents-error-details" className="cursor-pointer font-mono text-[9px] tracking-[0.22em] uppercase text-nex-muted">Technical details</summary>
            <p className="mt-2 font-mono text-[10px] text-nex-muted break-words">{error.technical}</p>
          </details>
        )}
      </div>
    </div>
  );
}

const Field = ({ icon: Icon, label, value }) => (
  <div className="flex items-start gap-3 p-3 border border-white/5 rounded-sm bg-white/[0.02]">
    <Icon className="h-4 w-4 mt-0.5 text-nex-gold" />
    <div>
      <div className="font-mono text-[9px] tracking-[0.22em] uppercase text-nex-muted">{label}</div>
      <div className="text-nex-silver mt-1">{value || "—"}</div>
    </div>
  </div>
);
