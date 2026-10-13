import React, { useEffect, useState } from "react";
import { Download, RotateCw } from "lucide-react";
import { toast } from "sonner";
import { BUCKET_LABEL, finApi, finErr, finPref, money } from "@/lib/financeApi";
import { btnGold, Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import ReportTable from "@/components/nds/windows/finance/ReportTable";

const REPORTS = [
  ["period_summary", "Period Summary"], ["resident_ledger", "Resident Ledger"], ["staff_payroll", "Staff Payroll"],
  ["penalties", "Penalties"], ["invoice_aging", "Invoice Aging"], ["rent_roll", "Rent Roll Status"],
  ["program_fees", "Program Fee Status"], ["agency_distributions", "Agency Distributions"], ["clearinghouse", "Clearinghouse Variance"],
];
const NO_RANGE = { invoice_aging: "As of today · date range not applied", clearinghouse: "All periods · date range not applied" };
const iso = (d) => d.toISOString().slice(0, 10);
const monthStart = () => { const d = new Date(); return iso(new Date(d.getFullYear(), d.getMonth(), 1)); };

function Balances({ label, data, testid }) {
  return (
    <div data-testid={testid} className="flex flex-wrap gap-x-4 gap-y-1 text-xs"><span className="font-mono text-[9px] tracking-[0.2em] uppercase text-nex-muted">{label}</span>
      {Object.entries(data).filter(([, v]) => v !== 0).map(([b, v]) => <span key={b} className="text-nex-silver">{BUCKET_LABEL[b] || b} <span className="font-mono text-nex-gold">{money(v)}</span></span>)}
      {Object.values(data).every((v) => v === 0) && <span className="text-nex-muted">all zero</span>}
    </div>
  );
}

function ReportView({ name, params }) {
  const [state, load] = useLoad(() => (name === "resident_ledger" && !params.resident_id ? Promise.resolve(null) : finApi.get(`/reports/${name}`, params)), [name, params.date_from, params.date_to, params.resident_id]);
  if (name === "resident_ledger" && !params.resident_id) return <Empty testid="fin-rep-pick-resident">Select a resident to run this report.</Empty>;
  if (state.loading && !state.data) return <Loading testid="fin-rep-loading" label="Running report…" />;
  if (state.error) return <ErrorBox testid="fin-rep-error" error={state.error} onRetry={load} />;
  const d = state.data;
  if (!d) return null;
  return (
    <div className="space-y-3">
      {d.opening && <Balances label="Opening" data={d.opening} testid="fin-rep-opening" />}
      {d.rows.length ? <ReportTable report={d} testid="fin-rep-table" /> : <Empty testid="fin-rep-empty">No rows for this range.</Empty>}
      {d.closing && <Balances label="Closing" data={d.closing} testid="fin-rep-closing" />}
      {d.status_counts && <div data-testid="fin-rep-status-counts" className="text-xs text-nex-muted">{Object.entries(d.status_counts).map(([k, v]) => `${k}: ${v}`).join(" · ")}</div>}
    </div>
  );
}

export default function FinReportsContent() {
  const isSuper = useIsSuper();
  const [name, setName] = useState(() => finPref.get("reports_view", "period_summary"));
  const [from, setFrom] = useState(() => finPref.get("reports_from", monthStart()));
  const [to, setTo] = useState(() => finPref.get("reports_to", iso(new Date())));
  const [rid, setRid] = useState(() => finPref.get("reports_resident", ""));
  const [residents, setResidents] = useState([]);
  const [nonce, setNonce] = useState(0);
  useEffect(() => { if (isSuper) finApi.get("/residents", { status: "all" }).then((d) => setResidents(d.residents)).catch(() => {}); }, [isSuper]);
  const persist = (k, set) => (v) => { finPref.set(k, v); set(v); };
  if (!isSuper) return <Empty testid="fin-rep-forbidden">Only a Super Admin can view finance reports.</Empty>;
  const params = { date_from: from, date_to: to, ...(name === "resident_ledger" && rid ? { resident_id: rid } : {}) };
  const exportCsv = () => finApi.download(`/reports/${name}/csv`, params, `tea_${name}_${from}_${to}.csv`).catch((e) => toast.error(finErr(e)));
  return (
    <div data-testid="fin-rep-content" className="flex flex-col h-full">
      <div className="px-5 py-3 border-b border-white/10 space-y-3">
        <div className="flex flex-wrap items-end gap-2">
          <label className="space-y-1"><span className="nds-label-dim text-[9px] block">From</span><input type="date" value={from} max={to} onChange={(e) => persist("reports_from", setFrom)(e.target.value)} data-testid="fin-rep-from" className={`${field} !py-1`} /></label>
          <label className="space-y-1"><span className="nds-label-dim text-[9px] block">To</span><input type="date" value={to} min={from} onChange={(e) => persist("reports_to", setTo)(e.target.value)} data-testid="fin-rep-to" className={`${field} !py-1`} /></label>
          {name === "resident_ledger" && (
            <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Resident</span>
              <select value={rid} onChange={(e) => persist("reports_resident", setRid)(e.target.value)} data-testid="fin-rep-resident" className={`${field} !py-1 w-48`}>
                <option value="">Select…</option>{residents.map((r) => <option key={r.id} value={r.id}>{r.first_name} {r.last_name}</option>)}
              </select></label>
          )}
          <button type="button" onClick={() => setNonce((n) => n + 1)} data-testid="fin-rep-refresh" aria-label="Refresh" className="ml-auto p-1.5 text-nex-muted hover:text-nex-gold"><RotateCw className="h-3.5 w-3.5" /></button>
          <button type="button" onClick={exportCsv} disabled={name === "resident_ledger" && !rid} data-testid="fin-rep-export" className={`${btnGold} inline-flex items-center gap-1.5`}><Download className="h-3 w-3" /> Export CSV</button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {REPORTS.map(([k, l]) => (
            <button key={k} type="button" onClick={() => persist("reports_view", setName)(k)} data-testid={`fin-rep-tab-${k}`} aria-pressed={name === k}
              className={`px-2.5 py-1 rounded-full border font-mono text-[9px] tracking-[0.16em] uppercase transition-colors ${name === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`}>{l}</button>
          ))}
        </div>
        {NO_RANGE[name] && <div data-testid="fin-rep-range-note" className="font-mono text-[9px] tracking-[0.2em] uppercase text-nex-muted">{NO_RANGE[name]}</div>}
      </div>
      <div className="flex-1 overflow-y-auto p-5"><ReportView key={`${name}-${nonce}`} name={name} params={params} /></div>
    </div>
  );
}
