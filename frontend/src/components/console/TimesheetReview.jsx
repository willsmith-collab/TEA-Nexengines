import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import InvoiceForm from "@/components/nds/windows/finance/InvoiceForm";
import { TS_STATUS } from "@/components/vendor/Timesheets";
import { Btn, Modal, inputCls } from "./kit";

const money = (n) => `$${Number(n || 0).toFixed(2)}`;
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });

const prefill = (x) => ({ vendor_id: x.fin_vendor_id || "", resident_ids: [x.resident_id], period_start: x.week_start, period_end: x.week_end, invoice_date: today(),
  line: { description: `${x.resident_name} · ${x.total_hours} hrs`, quantity: String(x.total_hours), unit_amount: String(x.hourly_wage), bucket: "payroll" } });

const Actions = ({ x, onDone }) => {
  const [back, setBack] = useState(false);
  const [inv, setInv] = useState(false);
  const [note, setNote] = useState("");
  const act = async (action) => {
    try { await apiClient.post(`/cv/admin/timesheets/${x.id}/review`, { action, note }); toast.success({ start: "Marked under review", approve: "Approved", return: "Sent back" }[action]); setBack(false); onDone(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const linked = async (invoiceId) => {
    try { await apiClient.post(`/cv/admin/timesheets/${x.id}/invoiced`, { invoice_id: invoiceId }); toast.success("Invoice created from the timesheet"); setInv(false); onDone(); }
    catch (e) { toast.error(`Invoice was created but not linked: ${formatApiError(e)}. Don't create it again — reload and check Finance → Invoices.`); setInv(false); onDone(); }
  };
  return (
    <>
      {x.status === "submitted" && <Btn className="mr-1" data-testid={`ts-start-${x.id}`} onClick={() => act("start")}>Start review</Btn>}
      {["submitted", "under_review"].includes(x.status) && <Btn className="mr-1" data-testid={`ts-approve-${x.id}`} onClick={() => act("approve")}>Approve</Btn>}
      {x.status === "approved" && <Btn className="mr-1" data-testid={`ts-invoice-${x.id}`} onClick={() => setInv(true)}>Create invoice</Btn>}
      {["submitted", "under_review", "approved"].includes(x.status) && <Btn tone="red" data-testid={`ts-return-${x.id}`} onClick={() => setBack(true)}>Send back</Btn>}
      {x.status === "invoiced" && <span className="text-[11px] text-emerald-300" data-testid={`ts-invoice-number-${x.id}`}>{x.invoice_number}</span>}
      {back && <Modal open onClose={() => setBack(false)} title="Send back to the vendor" testId={`ts-return-dialog-${x.id}`}>
        <div className="space-y-3 text-left"><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why are you sending it back?" data-testid={`ts-return-note-${x.id}`} className={inputCls} />
          <div className="flex justify-end gap-2"><Btn tone="muted" onClick={() => setBack(false)}>Cancel</Btn><Btn tone="red" disabled={!note.trim()} data-testid={`ts-return-confirm-${x.id}`} onClick={() => act("return")}>Send back</Btn></div></div>
      </Modal>}
      {inv && <Modal open onClose={() => setInv(false)} title={`Invoice from timesheet · ${x.resident_name}`} testId={`ts-invoice-dialog-${x.id}`}>
        <div className="text-left">
          {!x.fin_vendor_id && <p className="text-[11px] text-amber-300 mb-2">This vendor has no finance vendor record yet — pick the vendor below.</p>}
          <InvoiceForm prefill={prefill(x)} onCancel={() => setInv(false)} onDone={linked} /></div>
      </Modal>}
    </>
  );
};

const Row = ({ x, onDone }) => {
  const [l, c] = TS_STATUS[x.status] || [x.status, ""];
  return (
    <tr className="border-t border-white/5 align-top" data-testid={`ts-review-${x.id}`}>
      <td className="p-2">{x.company}</td><td className="p-2">{x.resident_name}</td>
      <td className="p-2 whitespace-nowrap">{x.week_start} → {x.week_end}<div className="text-white/40 text-[10px]">{x.days.map((d) => `${d.date.slice(5)}: ${d.hours}h`).join(" · ")}</div></td>
      <td className="p-2 whitespace-nowrap" data-testid={`ts-review-pay-${x.id}`}>{x.total_hours} h × {money(x.hourly_wage)} = <b>{money(x.wages)}</b>{x.tips > 0 && <div className="text-white/50">+ {money(x.tips)} tips</div>}</td>
      <td className="p-2 text-[10px] text-white/60 whitespace-nowrap" data-testid={`ts-review-split-${x.id}`}>{x.split.rule === "safety_floor" ? "35% floor" : "Standard"} · Rent {money(x.split.rent)} · PACT {money(x.split.case_management)}
        <div>Cash in hand {money(x.split.cash_in_hand)}{x.tips > 0 ? " (incl. tips)" : ""}</div></td>
      <td className={`p-2 text-[11px] ${c}`} data-testid={`ts-review-status-${x.id}`}>{l}{x.status === "returned" && x.review_note ? <div className="text-red-300/80 max-w-[180px]" data-testid={`ts-review-note-${x.id}`}>{x.review_note}</div> : null}{x.notes ? <div className="text-white/40 max-w-[180px] truncate">{x.notes}</div> : null}</td>
      <td className="p-2 text-right whitespace-nowrap"><Actions x={x} onDone={onDone} /></td>
    </tr>
  );
};

/** Staff queue for vendor timesheets. Approve, then create the billable invoice from it. Nothing posts to a paycheck from here. */
export const TimesheetReview = () => {
  const [st, setSt] = useState("open");
  const [rows, setRows] = useState([]);
  const load = useCallback(() => apiClient.get("/cv/admin/timesheets", { params: { status: st } }).then(({ data }) => setRows(data.timesheets)).catch(() => {}), [st]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-3" data-testid="ts-review">
      <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-[10px] tracking-[0.2em] uppercase text-white/50">Vendor timesheets</span>
        {["open", "invoiced", "returned", "all"].map((k) => <button key={k} type="button" onClick={() => setSt(k)} data-testid={`ts-review-filter-${k}`} className={`px-2 py-0.5 text-[10px] font-mono uppercase border rounded-sm ${st === k ? "border-[#d4a017] text-[#d4a017]" : "border-white/10 text-white/50"}`}>{k === "open" ? "pending" : k}</button>)}</div>
      <div className="border border-white/10 overflow-x-auto"><table className="w-full text-xs">
        <thead className="text-white/40 font-mono uppercase text-[10px]"><tr><th className="p-2 text-left">Vendor</th><th className="p-2 text-left">Worker</th><th className="p-2 text-left">Week</th><th className="p-2 text-left">Pay</th><th className="p-2 text-left">Split (tips excluded)</th><th className="p-2 text-left">Status</th><th /></tr></thead>
        <tbody>{rows.map((x) => <Row key={x.id} x={x} onDone={load} />)}{!rows.length && <tr><td colSpan={7} className="p-3 text-white/40">Nothing here.</td></tr>}</tbody></table></div>
    </div>
  );
};
