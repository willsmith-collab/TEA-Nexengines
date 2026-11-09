import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import React, { useEffect, useState } from "react";
import { FileDown, FileSpreadsheet, Play } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { btnGold, Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import ReportTable from "@/components/nds/windows/finance/ReportTable";
import { SpendReport } from "@/components/nds/windows/finance/flow/SpendReport";
import { useAuth } from "@/lib/auth";
import { BANK_CARD } from "@/lib/placement";

const KINDS = [["period_summary", "Whole month"], ["resident_ledger", "One resident"], ["category", "One category"], ["staff_payroll", "Staff payroll"],
  ["penalties", "Penalties"], ["rent_roll", "Rent roll"], ["program_fees", "Program fees"], ["invoice_aging", "Invoice aging"], ["agency_distributions", "Agency distributions"], ["clearinghouse", "Clearinghouse"]];
const BANK = ["bank_report", "Bank Report"];
const SPEND = ["spend_report", "Spending Report"];

function Preview({ name, params }) {
  const [state, load] = useLoad(() => finApi.get(`/reports/${name}`, params), [name, JSON.stringify(params)]);
  if (state.loading && !state.data) return <Loading testid="flow-rep-loading" label="Running report…" />;
  if (state.error) return <ErrorBox testid="flow-rep-error" error={state.error} onRetry={load} />;
  return state.data.rows.length ? <ReportTable report={state.data} testid="flow-rep-table" /> : <Empty testid="flow-rep-empty">No rows for this range.</Empty>;
}

/** Pull an individual report for any range: preview it, or download as PDF / spreadsheet. */
export function PullReport({ from: f0, to: t0, categories }) {
  const [name, setName] = useState("period_summary");
  const [from, setFrom] = useState(f0);
  const [to, setTo] = useState(t0);
  const [rid, setRid] = useState("");
  const [cat, setCat] = useState(categories[0]?.key || "paychecks");
  const [residents, setResidents] = useState([]);
  const [run, setRun] = useState(null);
  const isSuper = useIsSuper();
  const { user } = useAuth();
  const bankAccess = isSuper || ["edit", "view"].includes(user?.card_access?.[BANK_CARD]);
  const bank = name === "bank_report";
  useEffect(() => { finApi.get("/residents", { status: "all" }).then((d) => setResidents(d.residents)).catch(() => {}); }, []);
  const params = { date_from: from, date_to: to, ...(name === "resident_ledger" ? { resident_id: rid } : {}), ...(name === "category" ? { category: cat } : {}) };
  const ready = from && to && from <= to && (name !== "resident_ledger" || rid);
  const dl = (fmt) => (bank ? finApi.download("/bank-report/pdf", { date_from: from, date_to: to }, `TEA_Bank_Report_${from}_to_${to}.pdf`)
    : finApi.download(`/reports/${name}/${fmt}`, params, `tea_${name}_${from}_${to}.${fmt}`)).catch((e) => toast.error(finErr(e)));
  return (
    <div className="space-y-4" data-testid="flow-report">
      <div className="grid gap-2 grid-cols-2 sm:grid-cols-5">{[...KINDS, ...(isSuper ? [BANK] : []), ...(bankAccess ? [SPEND] : [])].map(([k, l]) => (
        <button key={k} type="button" onClick={() => { setName(k); setRun(null); }} data-testid={`flow-rep-kind-${k}`}
          className={`p-3 rounded-md border text-left text-sm transition-colors ${name === k ? "border-nex-gold bg-nex-gold/10 text-nex-gold" : "border-white/10 text-nex-silver hover:border-white/30"}`}>{l}</button>))}</div>
      {name === "spend_report" ? <SpendReport key={f0} start={f0} /> : <>
      <div className="flex flex-wrap items-end gap-2">
        <label className="space-y-1"><span className="nds-label-dim text-[9px] block">From</span><input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} data-testid="flow-rep-from" className={`${field} !py-1`} /></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px] block">To</span><input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} data-testid="flow-rep-to" className={`${field} !py-1`} /></label>
        {name === "resident_ledger" && <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Resident</span><select value={rid} onChange={(e) => setRid(e.target.value)} data-testid="flow-rep-resident" className={`${field} !py-1 w-52`}>
          <option value="">Select…</option>{residents.map((r) => <option key={r.id} value={r.id}>{r.first_name} {r.last_name}</option>)}</select></label>}
        {name === "category" && <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Category</span><select value={cat} onChange={(e) => setCat(e.target.value)} data-testid="flow-rep-category" className={`${field} !py-1 w-48`}>
          {categories.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</select></label>}
      </div>
      <div className="flex flex-wrap gap-2">
        {bank && <p className="w-full text-[11px] text-nex-muted" data-testid="flow-rep-bank-note">Bank-ready PDF for loan applications and cash-flow verification: cover page, cash flow summary, ...1403 and Petty Cash balances and history, payroll and vendor payments, income by source, and liabilities.</p>}
        {!bank && <button type="button" disabled={!ready} onClick={() => setRun({ name, params })} data-testid="flow-rep-run" className={`${btnGold} inline-flex items-center gap-1.5`}><Play className="h-3 w-3" /> Preview</button>}
        <button type="button" disabled={!ready} onClick={() => dl("pdf")} data-testid="flow-rep-pdf" className={`${btnGold} inline-flex items-center gap-1.5`}><FileDown className="h-3 w-3" /> {bank ? "Generate Bank Report" : "PDF"}</button>
        {!bank && <button type="button" disabled={!ready} onClick={() => dl("csv")} data-testid="flow-rep-csv" className={`${btnGold} inline-flex items-center gap-1.5`}><FileSpreadsheet className="h-3 w-3" /> Spreadsheet</button>}
      </div>
      {run && <Preview name={run.name} params={run.params} />}
      </>}
    </div>
  );
}
