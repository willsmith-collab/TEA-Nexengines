import React from "react";
import { money } from "@/lib/financeApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const BUCKETS = [["checking", "Cash in Hand"], ["savings", "Savings"], ["escrow", "Escrow"], ["program_fee", "Program fee"], ["case_management", "Case management"], ["loan", "Line of Credit"]];
const LBL = Object.fromEntries(BUCKETS);
const CFG = {
  key: "director_credits", api: "/director-credits", testid: "fin-dc", label: "Credit", plural: "director credits", refType: "director_credit", saOnly: true,
  summaryTone: "blue", summaryText: (s) => `${s.count} active unapplied · ${money(s.amount)}`,
  chips: { active: ["blue", "Active"], applied: ["green", "Applied"], voided: ["darkgrey", "Voided"] },
  form: [{ k: "resident_id", label: "Resident", type: "resident" }, { k: "credit_date", label: "Credit date", type: "date" },
    { k: "bucket", label: "Bucket", type: "select", options: BUCKETS }, { k: "amount", label: "Amount", type: "number" }, { k: "reason", label: "Reason", type: "text", wide: true }],
  actions: [
    { name: "apply", label: "Apply to account", from: ["active"], sa: true, tone: "green" },
    { name: "void", label: "Void", from: ["active", "applied"], sa: true, tone: "red", note: true, placeholder: "Void reason (required)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.resident_name}</span><span className="font-mono text-[10px] text-nex-muted">{r.credit_date}</span><span className="text-xs text-nex-muted">{LBL[r.bucket]}</span><span className="text-xs text-nex-muted truncate max-w-[220px]">{r.reason}</span></>,
  amount: (r) => money(r.amount),
  title: (r) => `${r.resident_name} · ${LBL[r.bucket]}`,
  fields: (r) => [["Resident", r.resident_name], ["Bucket", LBL[r.bucket]], ["Amount", money(r.amount)], ["Credit date", r.credit_date], ["Reason", r.reason], ["Applied", r.applied_at?.slice(0, 10)]],
};
export default function FinDirectorCreditsContent() { return <WorkflowContent cfg={CFG} />; }
