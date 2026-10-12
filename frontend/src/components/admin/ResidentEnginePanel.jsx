/**
 * ResidentEnginePanel — admin table that shows residents pulled from the
 * hoh2life DB via /api/admin/residents. Only renders when the active NDS
 * vertical === 'resident_engine'.
 */
import React, { useEffect, useState } from "react";
import axios from "axios";
import { useNexOs } from "@/lib/nexOs";
import { useAuth } from "@/lib/auth";
import { Loader2, Users, Database, AlertTriangle } from "lucide-react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const tokenHeader = () => {
  try {
    const t = localStorage.getItem("nex_token");
    return t ? { Authorization: `Bearer ${t}` } : {};
  } catch {
    return {};
  }
};

export default function ResidentEnginePanel() {
  const { vertical } = useNexOs();
  const { user } = useAuth();
  const active = vertical === "resident_engine";

  const [state, setState] = useState({ loading: true, rows: [], source: "", conn: null, error: null });

  useEffect(() => {
    if (!active) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    axios
      .get(`${API}/admin/residents`, { headers: tokenHeader() })
      .then(({ data }) => {
        if (!alive) return;
        setState({
          loading: false,
          rows: data.residents || [],
          source: data.source,
          conn: data.connection,
          error: null,
        });
      })
      .catch((e) => {
        if (!alive) return;
        setState({ loading: false, rows: [], source: "", conn: null, error: e.response?.data?.detail || "Failed to load residents" });
      });
    return () => {
      alive = false;
    };
  }, [active, user?.id]);

  if (!active) return null;

  return (
    <section data-testid="resident-engine-panel" className="rounded-xl border border-amber-400/30 bg-[#0A0612]/70 p-6 lg:p-8 shadow-xl">
      <header className="flex items-start justify-between gap-6 flex-wrap mb-6">
        <div>
          <div className="font-mono text-[10px] tracking-[0.3em] uppercase text-amber-300 mb-2">// RESIDENT ENGINE · DATA PIPELINE</div>
          <h2 className="text-2xl md:text-3xl font-bold tracking-tight text-white">Residents · hoh2life source</h2>
          <p className="text-sm text-slate-400 mt-1 max-w-xl">
            Read-only connection into the hoh2life resident roster. Set <code className="text-amber-300">HOH2_MONGO_URL</code> in backend/.env to point at your production database; otherwise this falls back to the seeded preview records below.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <ConnectionBadge source={state.source} conn={state.conn} />
          <div data-testid="resident-count-chip" className="flex items-center gap-2 px-3 py-2 bg-amber-300/10 border border-amber-400/40 rounded-sm">
            <Users className="h-4 w-4 text-amber-300" />
            <span className="font-mono text-xs text-amber-200" data-testid="resident-count">{state.rows.length}</span>
            <span className="font-mono text-[10px] tracking-widest uppercase text-amber-300">residents</span>
          </div>
        </div>
      </header>

      {state.loading ? (
        <div className="flex items-center gap-3 text-slate-400 py-10 justify-center" data-testid="resident-loading">
          <Loader2 className="h-5 w-5 animate-spin text-amber-300" /> Loading residents...
        </div>
      ) : state.error ? (
        <div data-testid="resident-error" className="flex items-start gap-3 border border-red-400/40 bg-red-500/10 rounded-sm p-4 text-red-200">
          <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
          <div className="text-sm">
            <div className="font-semibold">{state.error}</div>
            <div className="text-red-300/70 mt-1 text-xs">Make sure you are signed in with your Super Admin token.</div>
          </div>
        </div>
      ) : state.rows.length === 0 ? (
        <div data-testid="resident-empty" className="text-center py-10 text-slate-500">No resident records found in the configured source.</div>
      ) : (
        <div className="overflow-x-auto border border-white/10 rounded-sm">
          <table className="w-full text-sm" data-testid="resident-table">
            <thead>
              <tr className="bg-white/5 text-left">
                <Th>Resident ID</Th>
                <Th>Name</Th>
                <Th>Status</Th>
                <Th className="hidden md:table-cell">Phase</Th>
                <Th className="hidden lg:table-cell">Bed</Th>
                <Th className="hidden lg:table-cell">Intake</Th>
              </tr>
            </thead>
            <tbody>
              {state.rows.map((r, i) => (
                <tr
                  key={r.resident_id || i}
                  data-testid={`resident-row-${r.resident_id || i}`}
                  className="border-t border-white/5 hover:bg-amber-300/5 transition-colors"
                >
                  <Td mono>{r.resident_id}</Td>
                  <Td className="text-white font-medium">{r.name}</Td>
                  <Td>
                    <StatusBadge value={r.status} />
                  </Td>
                  <Td className="hidden md:table-cell text-slate-400">{r.phase || "—"}</Td>
                  <Td className="hidden lg:table-cell text-slate-400">{r.bed || "—"}</Td>
                  <Td className="hidden lg:table-cell text-slate-500 font-mono text-xs">
                    {r.intake_date ? String(r.intake_date).slice(0, 10) : "—"}
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const Th = ({ children, className = "" }) => (
  <th className={`px-4 py-2.5 font-mono text-[10px] tracking-[0.22em] uppercase text-slate-400 ${className}`}>{children}</th>
);
const Td = ({ children, mono = false, className = "" }) => (
  <td className={`px-4 py-3 text-slate-200 ${mono ? "font-mono text-xs text-amber-200" : ""} ${className}`}>{children}</td>
);
const StatusBadge = ({ value = "" }) => {
  const v = String(value).toLowerCase();
  const tone = v.includes("triage")
    ? "bg-pine/20 text-pine-200 border-pine/40"
    : v.includes("sanctuary") || v.includes("pillar")
    ? "bg-amber-300/15 text-amber-200 border-amber-400/40"
    : v.includes("career")
    ? "bg-teal-500/15 text-teal-200 border-teal-400/40"
    : v.includes("alumni") || v.includes("grad")
    ? "bg-emerald-500/15 text-emerald-200 border-emerald-400/40"
    : "bg-slate-500/15 text-slate-300 border-slate-400/40";
  return (
    <span className={`inline-flex items-center px-2.5 py-1 border rounded-full font-mono text-[10px] tracking-[0.18em] uppercase ${tone}`}>
      {value || "—"}
    </span>
  );
};
const ConnectionBadge = ({ source, conn }) => {
  if (!source) return null;
  const live = source === "hoh2life";
  return (
    <div
      data-testid="resident-connection-badge"
      data-source={source}
      className={`flex items-center gap-2 px-3 py-2 border rounded-sm ${live ? "border-emerald-400/50 bg-emerald-500/10" : "border-slate-400/40 bg-slate-500/10"}`}
    >
      <Database className={`h-4 w-4 ${live ? "text-emerald-300" : "text-slate-400"}`} />
      <div className="font-mono text-[10px] tracking-[0.2em] uppercase">
        <div className={live ? "text-emerald-200" : "text-slate-300"}>{live ? "hoh2life · LIVE" : "preview · sample"}</div>
        <div className="text-[9px] text-slate-500 normal-case tracking-normal">
          db={conn?.db_name || "—"} · coll={conn?.collection || "—"}
        </div>
      </div>
    </div>
  );
};
