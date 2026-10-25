import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { CloudDownload, Loader2 } from "lucide-react";
import { apiClient, formatApiError } from "@/lib/auth";

const KEY = "tea_live_url";

/** Pull live data into this (preview) database — adds only records it doesn't have yet. Safe to run again any time. */
export function DataSyncPanel() {
  const [f, setF] = useState({ live_url: localStorage.getItem(KEY) || "", identifier: "", pin: "" });
  const [runs, setRuns] = useState([]);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => apiClient.get("/admin/data-sync/runs").then(({ data }) => setRuns(data.runs || [])).catch(() => {}), []);
  const running = runs[0]?.status === "running";
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (!running) return undefined; const t = setInterval(load, 3000); return () => clearInterval(t); }, [running, load]);
  const go = async () => {
    setBusy(true);
    try {
      localStorage.setItem(KEY, f.live_url.trim());
      await apiClient.post("/admin/data-sync/pull", f);
      setF((x) => ({ ...x, pin: "" }));
      toast.success("Sync started");
      load();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const last = runs[0];
  const input = "bg-black/40 border border-white/10 rounded-sm px-2 py-1.5 text-xs text-slate-100 focus:outline-none focus:border-nex-gold/60";
  return (
    <div className="card-industrial corner-tick p-4 mb-6 space-y-3" data-testid="data-sync-panel">
      <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.18em] text-nex-gold"><CloudDownload size={14} /> Copy live data into preview</div>
      <p className="text-xs text-slate-400">Adds every live record this preview doesn&apos;t have yet (matched by ID). Nothing here is changed or deleted, and the live app is only read. Run it again any time.</p>
      <div className="flex flex-wrap gap-2">
        <input className={`${input} flex-1 min-w-[220px]`} placeholder="Live app address (https://…)" value={f.live_url} onChange={(e) => setF({ ...f, live_url: e.target.value })} data-testid="data-sync-url" />
        <input className={input} placeholder="Live super admin email" value={f.identifier} onChange={(e) => setF({ ...f, identifier: e.target.value })} data-testid="data-sync-email" />
        <input className={`${input} w-28`} type="password" placeholder="PIN" value={f.pin} onChange={(e) => setF({ ...f, pin: e.target.value })} data-testid="data-sync-pin" />
        <button type="button" onClick={go} disabled={busy || running || !f.live_url || !f.identifier || !f.pin} data-testid="data-sync-start" className="tick-btn-secondary text-xs !py-2 !px-3 disabled:opacity-40">
          {busy || running ? <Loader2 size={13} className="animate-spin" /> : <CloudDownload size={13} />} {running ? "Syncing…" : "Pull from live"}
        </button>
      </div>
      {last && (
        <div className="text-xs text-slate-300" data-testid="data-sync-status">
          Last run: <b className={last.status === "failed" ? "text-red-300" : last.status === "done" ? "text-emerald-300" : "text-amber-200"}>{last.status}</b>
          {" · "}{new Date(last.started_at).toLocaleString()} · added {last.inserted.toLocaleString()} · already here {last.skipped.toLocaleString()}
          {last.error && <span className="block text-red-300">{last.error}</span>}
        </div>
      )}
    </div>
  );
}
