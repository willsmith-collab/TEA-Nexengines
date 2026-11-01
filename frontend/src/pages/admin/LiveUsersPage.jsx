import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Lock, Radio, Search } from "lucide-react";
import { apiClient, useAuth } from "@/lib/auth";

const PAGES = [["/admin/live-users", "Live Users"], ["/admin/contract-vendors", "Contract Vendors"], ["/admin/finance", "Finance"], ["/admin/users", "Users & Roles"],
  ["/admin/w/", "Desktop window"], ["/admin", "Desktop"], ["/os", "Desktop"], ["/vendor", "Vendor portal"], ["/portal/resident", "Resident portal"], ["/login", "Sign-in page"]];
const pageName = (p) => (!p ? "—" : p === "/" ? "Website home" : (PAGES.find(([k]) => p.startsWith(k)) || [null, p])[1]);
const dur = (s) => { const h = Math.floor(s / 3600); const m = Math.floor((s % 3600) / 60); return h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`; };
const ago = (iso) => { if (!iso) return "Never seen"; const s = Math.max(0, (Date.now() - new Date(iso)) / 1000); return s < 3600 ? `${Math.round(s / 60)}m ago` : s < 86400 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`; };
const TYPES = ["All", "Staff", "Partner", "Resident", "Contract Vendor"];

function Row({ r, tick }) {
  const id = r.key.replace(":", "-");
  return (
    <tr data-testid={`live-row-${id}`} className="border-t border-white/5">
      <td className="py-2.5 pr-3"><span data-testid={`live-status-${id}`} className={`inline-flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-[0.14em] ${r.online ? "text-emerald-300" : "text-white/35"}`}>
        <span className={`h-2 w-2 rounded-full ${r.online ? "bg-emerald-400 animate-pulse" : "bg-white/20"}`} />{r.online ? "Online" : "Offline"}</span></td>
      <td className="py-2.5 pr-3 text-white" data-testid={`live-name-${id}`}>{r.name}{r.company && r.company !== r.name && <span className="text-white/40"> · {r.company}</span>}</td>
      <td className="py-2.5 pr-3 text-white/70" data-testid={`live-type-${id}`}>{r.type}{r.disabled && <span className="text-white/35"> · inactive</span>}</td>
      <td className="py-2.5 pr-3" data-testid={`live-page-${id}`}>{r.online ? <><div className="text-white/90">{pageName(r.page)}</div>{r.section && <div className="text-[11px] text-nex-gold/80">{r.section}</div>}</>
        : <span className="text-white/35">{r.last_page ? `Last: ${pageName(r.last_page)}` : "—"}</span>}</td>
      <td className="py-2.5 text-right font-mono text-xs" data-testid={`live-time-${id}`}>{r.online ? <span className="text-emerald-200">{dur(r.active_seconds + tick)}</span> : <span className="text-white/35">{ago(r.last_seen)}</span>}</td>
    </tr>
  );
}

function LiveTable() {
  const [data, setData] = useState(null);
  const [tick, setTick] = useState(0);
  const [q, setQ] = useState("");
  const [type, setType] = useState("All");
  const [onlyOnline, setOnlyOnline] = useState(false);
  useEffect(() => {
    const load = () => apiClient.get("/presence/live").then(({ data: d }) => { setData(d); setTick(0); }).catch(() => {});
    load();
    const a = setInterval(load, 5000);
    const b = setInterval(() => setTick((t) => t + 1), 1000);
    return () => { clearInterval(a); clearInterval(b); };
  }, []);
  const rows = useMemo(() => (data?.rows || []).filter((r) => (!onlyOnline || r.online) && (type === "All" || r.type.startsWith(type) || (type === "Staff" && r.type === "Super admin"))
    && `${r.name} ${r.company || ""}`.toLowerCase().includes(q.trim().toLowerCase())), [data, q, type, onlyOnline]);
  if (!data) return <div className="text-white/50 text-sm" data-testid="live-loading">Loading…</div>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div data-testid="live-online-count" className="inline-flex items-center gap-2 rounded-full bg-emerald-500/10 border border-emerald-400/30 px-4 py-1.5 text-sm text-emerald-200"><Radio size={14} /> {data.online} online now</div>
        <div data-testid="live-total-count" className="text-sm text-white/50">{data.total} people with a PIN</div>
        <div className="relative ml-auto"><Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-white/40" />
          <input data-testid="live-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name…" className="pl-8 pr-3 py-1.5 bg-black/40 border border-white/10 rounded-sm text-sm text-white outline-none focus:border-nex-gold/60" /></div>
        <select data-testid="live-type-filter" value={type} onChange={(e) => setType(e.target.value)} className="px-2 py-1.5 bg-black/40 border border-white/10 rounded-sm text-sm text-white">{TYPES.map((t) => <option key={t}>{t}</option>)}</select>
        <label className="inline-flex items-center gap-2 text-sm text-white/70"><input type="checkbox" data-testid="live-online-only" checked={onlyOnline} onChange={(e) => setOnlyOnline(e.target.checked)} /> Online only</label>
      </div>
      <div className="overflow-x-auto border border-white/10 rounded-sm px-4">
        <table className="w-full text-sm min-w-[720px]" data-testid="live-table">
          <thead><tr className="text-left font-mono text-[10px] uppercase tracking-[0.2em] text-white/40"><th className="py-2.5">Status</th><th>Name</th><th>Account type</th><th>Where they are</th><th className="text-right">Active this session</th></tr></thead>
          <tbody>{rows.map((r) => <Row key={r.key} r={r} tick={tick} />)}</tbody>
        </table>
        {!rows.length && <div className="py-8 text-center text-white/40 text-sm" data-testid="live-empty">No one matches.</div>}
      </div>
      <p className="text-[11px] text-white/35">Updates every few seconds. Someone shows as online while their app is open and in front; a break of over 2 minutes starts a new session.</p>
    </div>
  );
}

/** Super Admin only: everyone with a sign-in PIN, who is online right now, where they are, and for how long. */
export default function LiveUsersPage() {
  const { user } = useAuth();
  return (
    <div className="min-h-screen bg-[#0B0F19] p-6 md:p-10 text-white" data-testid="live-users-page">
      <div className="max-w-6xl mx-auto">
        <Link to="/admin" data-testid="live-back" className="mono-body text-[11px] text-nex-chrome hover:text-nex-gold inline-flex items-center gap-2 mb-6"><ArrowLeft size={14} /> Back to Console</Link>
        <h1 className="serif-head text-4xl sm:text-5xl mb-8">Live Users</h1>
        {user?.role === "super_admin" ? <LiveTable /> : <div data-testid="live-denied" className="p-6 border border-white/10 flex items-center gap-3 text-white/70"><Lock size={16} className="text-nex-gold" /> Live Users is for super admins only.</div>}
      </div>
    </div>
  );
}
