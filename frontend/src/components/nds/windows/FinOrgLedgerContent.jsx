import React, { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";

const COLS = [["invoiced", "Invoice Sent"], ["received", "Payment Received from Employer"], ["distributed", "Distributed to Residents"], ["net", "TEA Net Position"]];
const TOTALS = [["invoiced", "Total invoiced to employers"], ["received", "Total received from employers"], ["distributed", "Total distributed to residents"], ["held", "Total currently held by TEA"]];
const tone = (v) => (v < 0 ? "text-red-300" : "text-nex-silver");
const monthLabel = (m) => new Date(`${m}-01T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });

function Totals({ t }) {
  return (
    <div data-testid="org-ledger-totals" className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {TOTALS.map(([k, l]) => (
        <div key={k} data-testid={`org-ledger-total-${k}`} className={`nds-card p-4 ${k === "held" ? "ring-1 ring-nex-gold/40" : ""}`}>
          <div className="nds-label">{l}</div>
          <div className={`mt-2 font-mono text-2xl ${k === "held" ? "text-nex-goldbright" : tone(t[k])}`}>{money(t[k])}</div>
        </div>))}
    </div>
  );
}

function Residents({ rows }) {
  if (!rows.length) return <p className="px-4 py-3 text-xs text-nex-muted">No residents on this week's invoices.</p>;
  return (
    <table className="w-full text-left text-xs">
      <thead><tr className="font-mono text-[9px] tracking-[0.14em] uppercase text-nex-muted">
        {["Resident", "Invoice", "Paycheck", "Rent", "Case Mgmt", "Distributed", "Employer payment"].map((h, i) => <th key={h} className={`px-3 py-1.5 font-normal ${i > 1 && i < 6 ? "text-right" : ""}`}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((x) => (
        <tr key={`${x.invoice_id}-${x.resident_id}`} data-testid={`org-ledger-res-${x.invoice_id}-${x.resident_id}`} className="border-t border-white/5">
          <td className="px-3 py-1.5 text-nex-silver">{x.name || "Resident"}</td>
          <td className="px-3 py-1.5 text-nex-muted">#{x.invoice_number} · {x.vendor || "—"}</td>
          <td className="px-3 py-1.5 text-right font-mono">{x.has_paycheck ? money(x.gross) : <span className="text-nex-muted">none yet</span>}</td>
          <td className="px-3 py-1.5 text-right font-mono">{money(x.rent)}</td>
          <td className="px-3 py-1.5 text-right font-mono">{money(x.case_management)}</td>
          <td className="px-3 py-1.5 text-right font-mono">{money(x.distributed)}</td>
          <td className="px-3 py-1.5"><span data-testid={`org-ledger-res-status-${x.invoice_id}-${x.resident_id}`} className={`inline-block px-2 py-0.5 rounded-sm font-mono text-[9px] uppercase tracking-[0.12em] ${x.status === "received" ? "bg-emerald-500/15 text-emerald-300 border border-emerald-400/30" : "bg-amber-400/15 text-amber-200 border border-amber-300/30"}`}>{x.status === "received" ? "Received" : "Waiting"}</span></td>
        </tr>))}</tbody>
    </table>
  );
}

function WeekRow({ w }) {
  const [open, setOpen] = useState(false);
  const waiting = w.residents.filter((x) => x.status === "waiting").length;
  return (
    <>
      <tr data-testid={`org-ledger-week-${w.week}`} onClick={() => setOpen(!open)} className="border-t border-white/5 cursor-pointer hover:bg-nex-gold/5 transition-colors">
        <td className="px-3 py-2 text-nex-silver whitespace-nowrap">{open ? <ChevronDown className="inline h-3.5 w-3.5 mr-1" /> : <ChevronRight className="inline h-3.5 w-3.5 mr-1" />}Week ending {w.week}
          <div className="text-[10px] text-nex-muted pl-5">{w.invoices.length} invoice{w.invoices.length === 1 ? "" : "s"} · {w.residents.length} resident{w.residents.length === 1 ? "" : "s"}{waiting ? ` · ${waiting} waiting` : ""}</div></td>
        {COLS.map(([k]) => <td key={k} data-testid={`org-ledger-week-${w.week}-${k}`} className={`px-3 py-2 text-right font-mono ${k === "net" ? "text-nex-goldbright" : tone(w[k])}`}>{money(w[k])}</td>)}
      </tr>
      {open && <tr data-testid={`org-ledger-week-${w.week}-residents`}><td colSpan={5} className="bg-black/30 border-t border-white/5"><Residents rows={w.residents} /></td></tr>}
    </>
  );
}

export default function FinOrgLedgerContent() {
  const isSuper = useIsSuper();
  const [month, setMonth] = useState("");
  const [s, load] = useLoad(() => (isSuper ? finApi.get("/org-ledger", month ? { month } : {}) : Promise.resolve(null)), [isSuper, month]);
  if (!isSuper) return <Empty testid="org-ledger-forbidden">Only a Super Admin can view the TEA Organization Ledger.</Empty>;
  if (s.loading && !s.data) return <Loading testid="org-ledger-loading" label="Loading TEA's ledger…" />;
  if (s.error) return <ErrorBox testid="org-ledger-error" error={s.error} onRetry={load} />;
  if (!s.data) return null;
  const d = s.data;
  return (
    <div data-testid="org-ledger" className="space-y-5 p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-xs text-nex-muted flex-1 min-w-[240px]">TEA's own money, separate from resident balances. Each amount counts in the month it happened. Distributed is pay minus rent and case management. Opening a week lists everyone on that week's invoices, all months included.</p>
        <select value={month || d.month} onChange={(e) => setMonth(e.target.value)} data-testid="org-ledger-month" className="[color-scheme:dark] bg-black/40 border border-white/10 text-nex-silver text-xs px-2 py-1.5 rounded-sm">
          {(d.months.length ? d.months : [d.month]).slice().reverse().map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
        </select>
      </div>
      <Totals t={d.totals} />
      {d.weeks.length ? (
        <div className="overflow-x-auto border border-white/10">
          <table data-testid="org-ledger-table" className="w-full min-w-[720px] text-left text-sm">
            <thead><tr className="font-mono text-[9px] tracking-[0.16em] uppercase text-nex-muted"><th className="px-3 py-2 font-normal">Pay week</th>
              {COLS.map(([k, l]) => <th key={k} className="px-3 py-2 font-normal text-right">{l}</th>)}</tr></thead>
            <tbody>{d.weeks.map((w) => <WeekRow key={w.week} w={w} />)}</tbody>
          </table>
        </div>) : <Empty testid="org-ledger-empty">No employer invoices, payments or distributions in {monthLabel(d.month)}.</Empty>}
    </div>
  );
}
