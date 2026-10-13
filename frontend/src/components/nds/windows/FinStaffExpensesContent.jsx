import React from "react";
import { money } from "@/lib/financeApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const CATS = [["mileage", "Mileage"], ["supplies", "Supplies"], ["meals", "Meals"], ["transportation", "Transportation"], ["other", "Other"]];
const NOTE = (ph) => ({ note: true, placeholder: ph });
const CFG = {
  key: "staff_expenses", api: "/staff-expenses", testid: "fin-exp", label: "Expense", plural: "expenses", refType: "staff_expense",
  docField: "receipt_url", summaryTone: "yellow",
  summaryText: (s) => `${s.count} pending approval · ${money(s.amount)}`,
  chips: { draft: ["grey", "Draft"], submitted: ["yellow", "Submitted"], approved: ["blue", "Approved"], reimbursed: ["green", "Reimbursed"], denied: ["red", "Denied"], voided: ["darkgrey", "Voided"] },
  form: [{ k: "staff_id", label: "Staff (super admin only)", type: "staff", optional: true }, { k: "expense_date", label: "Expense date", type: "date" },
    { k: "category", label: "Category", type: "select", options: CATS }, { k: "description", label: "Description", type: "text", wide: true }, { k: "amount", label: "Amount", type: "number" }],
  actions: [
    { name: "submit", label: "Submit for approval", from: ["draft"], tone: "gold" },
    { name: "approve", label: "Approve", from: ["submitted"], sa: true, tone: "blue" },
    { name: "deny", label: "Deny", from: ["submitted"], sa: true, tone: "red", ...NOTE("Denial reason (required)") },
    { name: "reimburse", label: "Mark reimbursed", from: ["approved"], sa: true, tone: "green" },
    { name: "void", label: "Void", from: ["draft", "submitted", "approved", "reimbursed", "denied"], sa: true, tone: "red", ...NOTE("Void reason (required)") },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.staff_name}</span><span className="font-mono text-[10px] text-nex-muted">{r.expense_date}</span><span className="text-xs text-nex-muted capitalize">{r.category}</span><span className="text-xs text-nex-muted truncate max-w-[220px]">{r.description}</span></>,
  amount: (r) => money(r.amount),
  title: (r) => `${r.staff_name} · ${r.description}`,
  fields: (r) => [["Staff", r.staff_name], ["Date", r.expense_date], ["Category", r.category], ["Amount", money(r.amount)], ["Approved", r.approved_at && `${r.approved_by?.name} · ${r.approved_at.slice(0, 10)}`], ["Reimbursed", r.reimbursed_at?.slice(0, 10)], ["Denial reason", r.denial_reason]],
};
export default function FinStaffExpensesContent() { return <WorkflowContent cfg={CFG} />; }
