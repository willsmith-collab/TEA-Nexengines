import React from "react";
import { money } from "@/lib/financeApi";
import { parApi, parPref } from "@/lib/partnerApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const KINDS = [["monthly", "Monthly"], ["one_time", "One-time"], ["in_kind", "In-kind"]];
const amt = (r) => (r.sponsorship_type === "in_kind" ? "In-kind" : `${money(r.amount)}${r.sponsorship_type === "monthly" ? "/mo" : ""}`);
const CFG = {
  key: "sponsorships", api: "/sponsorships", client: parApi, pref: parPref, testid: "par-sp", label: "Sponsorship", plural: "sponsorships",
  saOnly: true, noLedger: true, docLocked: ["cancelled"],
  summaryTone: "green", summaryText: (s) => `${s.count} active · ${money(s.monthly)}/mo committed`,
  chips: { active: ["green", "Active"], completed: ["grey", "Completed"], cancelled: ["red", "Cancelled"] },
  form: [{ k: "partner_id", label: "Partner (ambassador)", type: "partner", partnerTypes: ["org_ambassador"] }, { k: "sponsorship_type", label: "Type", type: "select", options: KINDS },
    { k: "amount", label: "Amount (blank for in-kind)", type: "number", optional: true }, { k: "start_date", label: "Start date", type: "date" },
    { k: "end_date", label: "End date (blank = ongoing)", type: "date", optional: true }, { k: "description", label: "Description", type: "text", wide: true },
    { k: "notes", label: "Notes", type: "text", optional: true }],
  actions: [
    { name: "complete", label: "Mark completed", from: ["active"], sa: true, tone: "green" },
    { name: "cancel", label: "Cancel", from: ["active"], sa: true, tone: "red", note: true, placeholder: "Cancellation note (required)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.partner_name}</span><span className="font-mono text-[10px] uppercase text-nex-muted">{r.sponsorship_type.replace("_", " ")}</span><span className="text-xs text-nex-muted truncate max-w-[220px]">{r.description}</span></>,
  amount: amt,
  title: (r) => `${r.partner_name} · ${r.description}`,
  fields: (r) => [["Partner", r.partner_name], ["Type", r.sponsorship_type.replace("_", " ")], ["Amount", amt(r)], ["Start", r.start_date], ["End", r.end_date || "Ongoing"], ["Cancel reason", r.cancel_reason], ["Notes", r.notes]],
};
export default function ParSponsorshipsContent() { return <WorkflowContent cfg={CFG} />; }
