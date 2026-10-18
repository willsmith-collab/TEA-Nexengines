import React, { useEffect, useState } from "react";
import axios from "axios";
import { Loader2, RefreshCw, Search } from "lucide-react";
import { FIX_GUIDES } from "@/lib/fixGuides";
import { HowToFix } from "@/components/nds/HowToFix";
import { OpenResidentButton } from "@/components/nds/OpenResidentButton";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/problems`;
const when = (v) => (v ? String(v).slice(0, 10) : "");

/** Every open flag across the platform; each row has its fix steps. Rows disappear on their own once the record is fixed. */
export default function OpsProblemsContent() {
  const [d, setD] = useState(null);
  const [code, setCode] = useState("");
  const [q, setQ] = useState("");
  const load = () => axios.get(API, { headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } }).then((r) => setD(r.data)).catch(() => setD({ problems: [], counts: {}, total: 0, error: true }));
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    const evs = ["fin:paycheck-logged", "problems:changed"];
    evs.forEach((e) => window.addEventListener(e, load));
    return () => { clearInterval(t); evs.forEach((e) => window.removeEventListener(e, load)); };
  }, []);
  if (!d) return <div className="p-6 flex items-center gap-2 text-nex-muted text-sm"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>;
  const needle = q.trim().toLowerCase();
  const rows = d.problems.filter((p) => (!code || p.code === code) && (!needle || `${p.resident_name || ""} ${p.title} ${p.detail}`.toLowerCase().includes(needle)));
  const chip = (k, label, n) => (
    <button key={k || "all"} type="button" onClick={() => setCode(k)} data-testid={`problems-filter-${k || "all"}`} aria-pressed={code === k}
      className={`px-2.5 py-1 rounded-full border font-mono text-[9px] tracking-[0.16em] uppercase transition-colors ${code === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`}>{label} · {n}</button>
  );
  return (
    <div data-testid="problems-inbox" className="p-5 space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <span data-testid="problems-total" className="text-2xl font-semibold text-nex-silver">{d.total} open</span>
        <span className="text-xs text-nex-muted">Problems clear themselves once the record is fixed.</span>
        <label className="relative ml-auto"><Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3 w-3 text-nex-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search resident or problem" data-testid="problems-search"
            className="pl-7 pr-2 py-1.5 w-60 bg-black/40 border border-white/10 rounded-sm text-sm text-nex-silver focus:outline-none focus:border-nex-gold/60" /></label>
        <button type="button" onClick={load} data-testid="problems-refresh" aria-label="Refresh" className="text-nex-muted hover:text-nex-gold"><RefreshCw className="h-4 w-4" /></button>
      </div>
      {d.error && <p data-testid="problems-error" className="text-sm text-red-300">Couldn't load problems. Press refresh to try again.</p>}
      <div className="flex flex-wrap gap-1.5">
        {chip("", "All", d.total)}
        {Object.entries(d.counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => chip(k, FIX_GUIDES[k]?.title || k, n))}
      </div>
      <ul className="border border-white/10 rounded-sm divide-y divide-white/5">
        {rows.map((p) => (
          <li key={p.id} data-testid={`problem-${p.id}`} className="px-4 py-3 space-y-1.5">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-sm text-amber-200 font-medium">{p.title}</span>
              {p.resident_name && <span className="text-sm text-nex-silver">· {p.resident_name}</span>}
              {p.resident_id && <OpenResidentButton residentId={p.resident_id} name={p.resident_name} testid={`open-resident-problem-${p.id}`} />}
              <span className="ml-auto font-mono text-[10px] text-nex-muted">{when(p.since)}</span>
            </div>
            {p.detail && <div className="text-xs text-nex-muted">{p.detail}</div>}
            <HowToFix code={p.code} ctx={{ ...p.ctx, problemId: p.id }} details={`${p.title} · ${p.resident_name || ""} · ${p.detail}`} testid={`problem-fix-${p.id.replace(/[^\w-]/g, "-")}`} />
          </li>
        ))}
        {!rows.length && <li data-testid="problems-empty" className="p-8 text-center text-sm text-nex-muted">Nothing open here. Nice work.</li>}
      </ul>
    </div>
  );
}
