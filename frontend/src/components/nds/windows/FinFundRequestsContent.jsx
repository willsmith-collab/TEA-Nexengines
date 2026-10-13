import React from "react";
import { money } from "@/lib/financeApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const CFG = {
  key: "fund_requests", api: "/fund-requests", testid: "fin-fr", label: "Fund request", plural: "fund requests", refType: "fund_request",
  summaryTone: "yellow", summaryText: (s) => `${s.count} pending · ${money(s.amount)} requested`,
  chips: { pending: ["yellow", "Pending"], approved: ["blue", "Approved"], denied: ["red", "Denied"], disbursed: ["green", "Disbursed"], voided: ["darkgrey", "Voided"] },
  form: [{ k: "resident_id", label: "Resident", type: "resident" }, { k: "request_date", label: "Request date", type: "date" },
    { k: "amount_requested", label: "Amount requested", type: "number" }, { k: "purpose", label: "Purpose", type: "text", wide: true }, { k: "notes", label: "Notes", type: "text", optional: true }],
  actions: [
    { name: "approve", label: "Approve", from: ["pending"], sa: true, tone: "blue", amount: true, placeholder: "Approved amount (blank = requested)" },
    { name: "deny", label: "Deny", from: ["pending"], sa: true, tone: "red", note: true, placeholder: "Denial reason (required)" },
    { name: "disburse", label: "Mark disbursed", from: ["approved"], sa: true, tone: "green" },
    { name: "void", label: "Void", from: ["pending", "approved", "denied", "disbursed"], sa: true, tone: "red", note: true, placeholder: "Void reason (required)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.resident_name}</span><span className="font-mono text-[10px] text-nex-muted">{r.request_date}</span><span className="text-xs text-nex-muted truncate max-w-[240px]">{r.purpose}</span></>,
  amount: (r) => (r.amount_approved != null ? `${money(r.amount_approved)} of ${money(r.amount_requested)}` : money(r.amount_requested)),
  title: (r) => `${r.resident_name} · ${r.purpose}`,
  fields: (r) => [["Resident", r.resident_name], ["Requested", money(r.amount_requested)], ["Approved", r.amount_approved != null && money(r.amount_approved)], ["Request date", r.request_date], ["Notes", r.notes], ["Disbursed", r.disbursed_at?.slice(0, 10)], ["Denial reason", r.denial_reason]],
};
export default function FinFundRequestsContent() { return <WorkflowContent cfg={CFG} />; }
