import React, { useState } from "react";
import { BUCKET_LABEL, money } from "@/lib/financeApi";
import { portalApi } from "@/lib/partnerApi";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";

const Field = ({ k, v }) => <div><div className="font-mono text-[9px] tracking-[0.2em] uppercase text-white/40">{k}</div><div className="text-sm text-white/90 break-words">{v ?? "—"}</div></div>;
const label = (k) => k.replace(/[._]/g, " ");

function ProfileTab({ r }) {
  return <div className="grid grid-cols-2 gap-4"><Field k="Name" v={`${r.first_name} ${r.last_name}`} /><Field k="Preferred" v={r.preferred_name} /><Field k="Phase" v={r.current_phase} /><Field k="Status" v={r.status} />
    <Field k="Assigned since" v={r.assignment?.assigned_at?.slice(0, 10) || "Broader access (no assignment)"} /><Field k="Assignment notes" v={r.assignment?.notes} /></div>;
}
function PillarTab({ d }) {
  const p = d.state?.pillar_progress || {};
  return (
    <div className="space-y-3">
      <div className="text-sm text-white/70">Overall {d.state?.completion_pct ?? 0}% · Phase {d.current_phase} · {d.state?.pace_status}</div>
      {Object.entries(p).map(([k, v]) => (
        <div key={k} className="space-y-1"><div className="flex text-sm"><span>{label(k)}</span><span className="ml-auto font-mono text-xs text-[#d4a017]">{v.assessed} weeks · {v.pct}%</span></div>
          <div className="h-1.5 bg-white/5 rounded-full"><div className="h-full bg-[#d4a017] rounded-full" style={{ width: `${Math.min(v.pct, 100)}%` }} /></div></div>
      ))}
    </div>
  );
}
function PhiTab({ d }) {
  const entries = Object.entries(d.answers || {});
  if (!entries.length) return <Empty testid="portal-phi-empty">No intake answers on file.</Empty>;
  return <div className="grid sm:grid-cols-2 gap-4">{entries.map(([k, v]) => <Field key={k} k={label(k)} v={typeof v === "object" ? JSON.stringify(v) : String(v)} />)}</div>;
}
function FinanceTab({ d }) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-3 gap-2">{Object.entries(d.balances).map(([b, v]) => <Field key={b} k={BUCKET_LABEL[b] || b} v={money(v)} />)}</div>
      {d.recent.length ? <ul className="divide-y divide-white/5 text-sm">{d.recent.map((t) => <li key={t.id} className="py-1.5 flex gap-3"><span className="font-mono text-[10px] text-white/40">{t.created_at.slice(0, 10)}</span><span>{t.type.replace(/_/g, " ")}</span><span className={`ml-auto font-mono text-xs ${t.direction === "credit" ? "text-emerald-300" : "text-red-300"}`}>{t.direction === "credit" ? "+" : "−"}{money(t.amount)}</span></li>)}</ul> : <Empty testid="portal-fin-empty">No transactions yet.</Empty>}
    </div>
  );
}

const SUB = [["profile", "Profile", "view_resident_profile", "", ProfileTab], ["pillar", "Pillar progress", "view_resident_pillar", "/pillar", PillarTab],
  ["phi", "Intake & PHI", "view_resident_phi", "/phi", PhiTab], ["finance", "Finance", "view_resident_finance", "/finance", FinanceTab]];

function ResidentDetail({ id, perms, onBack }) {
  const tabs = SUB.filter(([, , p]) => perms[p]?.granted);
  const [tab, setTab] = useState(tabs[0][0]);
  const [, , , path, Comp] = SUB.find(([k]) => k === tab);
  const [state, load] = useLoad(() => portalApi.get(`/portal/residents/${id}${path}`), [id, path]);
  return (
    <div data-testid="portal-resident-detail" className="space-y-4">
      <button type="button" onClick={onBack} data-testid="portal-resident-back" className="font-mono text-[10px] tracking-[0.2em] uppercase text-[#d4a017]">← All residents</button>
      <div className="flex flex-wrap gap-2">{tabs.map(([k, l]) => <button key={k} type="button" onClick={() => setTab(k)} data-testid={`portal-resident-tab-${k}`} className={`px-3 py-1 rounded-full border text-xs transition-colors ${tab === k ? "border-[#d4a017] text-[#d4a017]" : "border-white/10 text-white/60 hover:text-white"}`}>{l}</button>)}</div>
      {state.loading && !state.data ? <Loading testid="portal-resident-loading" /> : state.error ? <ErrorBox testid="portal-resident-error" error={state.error} onRetry={load} /> : state.data && <Comp r={state.data} d={state.data} />}
    </div>
  );
}

export default function PortalResidents({ perms }) {
  const [sel, setSel] = useState(null);
  const [state, load] = useLoad(() => portalApi.get("/portal/residents"), []);
  if (sel) return <ResidentDetail id={sel} perms={perms} onBack={() => setSel(null)} />;
  if (state.loading && !state.data) return <Loading testid="portal-residents-loading" />;
  if (state.error) return <ErrorBox testid="portal-residents-error" error={state.error} onRetry={load} />;
  const rows = state.data.residents;
  if (!rows.length) return <Empty testid="portal-residents-empty">You have no assigned residents yet.</Empty>;
  return (
    <ul data-testid="portal-residents-list" className="divide-y divide-white/5 border border-white/10 rounded-md">
      {rows.map((r) => (
        <li key={r.id}><button type="button" onClick={() => setSel(r.id)} data-testid={`portal-resident-${r.id}`} className="w-full text-left px-4 py-3 flex items-center gap-3 hover:bg-white/[0.03] transition-colors">
          <span className="font-medium">{r.preferred_name || r.first_name} {r.last_name}</span><span className="font-mono text-[10px] text-white/40">Phase {r.current_phase}</span>
          <span className="ml-auto text-xs text-white/40">{r.assignment ? `assigned ${r.assignment.assigned_at.slice(0, 10)}` : "broader access"}</span>
        </button></li>
      ))}
    </ul>
  );
}
