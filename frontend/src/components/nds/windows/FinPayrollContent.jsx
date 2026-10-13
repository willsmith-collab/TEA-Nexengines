import React from "react";
import { money } from "@/lib/financeApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";
import PayrollLines from "@/components/nds/windows/finance/PayrollLines";

const CFG = {
  key: "payroll", api: "/payroll", testid: "fin-pr", label: "Payroll run", plural: "payroll runs", refType: "payroll", saOnly: true,
  summaryTone: "blue", summaryText: (s) => `${s.count} approved awaiting pay · ${money(s.amount)} net`,
  chips: { draft: ["grey", "Draft"], approved: ["blue", "Approved"], paid: ["green", "Paid"], voided: ["darkgrey", "Voided"] },
  form: [{ k: "period_start", label: "Period start", type: "date" }, { k: "period_end", label: "Period end", type: "date" },
    { k: "notes", label: "Notes", type: "text", optional: true, wide: true }],
  actions: [
    { name: "approve", label: "Approve (locks lines)", from: ["draft"], sa: true, tone: "blue" },
    { name: "pay", label: "Mark paid", from: ["approved"], sa: true, tone: "green" },
    { name: "void", label: "Void", from: ["draft", "approved", "paid"], sa: true, tone: "red", note: true, placeholder: "Void reason (required)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.period_start} → {r.period_end}</span><span className="font-mono text-[10px] text-nex-muted">pays {r.pay_date}</span><span className="text-xs text-nex-muted">{r.line_items.length} line(s)</span></>,
  amount: (r) => `${money(r.total_net)} net`,
  title: (r) => `Payroll ${r.period_start} → ${r.period_end}`,
  fields: (r) => [["Pay date", r.pay_date], ["Total gross", money(r.total_gross)], ["Total net", money(r.total_net)], ["Approved", r.approved_at && `${r.approved_by?.name} · ${r.approved_at.slice(0, 10)}`], ["Paid", r.paid_at?.slice(0, 10)], ["Notes", r.notes]],
  Extra: ({ rec, reload }) => <PayrollLines key={`${rec.id}-${rec.status}-${rec.total_gross}`} rec={rec} reload={reload} />,
};
export default function FinPayrollContent() { return <WorkflowContent cfg={CFG} />; }
