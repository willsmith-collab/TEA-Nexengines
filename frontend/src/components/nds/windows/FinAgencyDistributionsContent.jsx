import React from "react";
import { money } from "@/lib/financeApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const TYPES = [["government", "Government"], ["nonprofit", "Nonprofit"], ["grant", "Grant"], ["other", "Other"]];
const CFG = {
  key: "agency_distributions", api: "/agency-distributions", testid: "fin-ad", label: "Agency distribution", plural: "agency distributions", refType: "agency_distribution", saOnly: true,
  summaryTone: "yellow", summaryText: (s) => `${s.count} pending · ${money(s.amount)}`,
  chips: { pending: ["yellow", "Pending"], processed: ["green", "Processed"], voided: ["darkgrey", "Voided"] },
  form: [{ k: "agency_name", label: "Agency name", type: "text" }, { k: "agency_type", label: "Agency type", type: "select", options: TYPES },
    { k: "direction", label: "Direction", type: "select", options: [["inbound", "Inbound"], ["outbound", "Outbound"]] },
    { k: "distribution_date", label: "Distribution date", type: "date" }, { k: "amount", label: "Amount", type: "number" },
    { k: "ref_number", label: "Ref / check #", type: "text", optional: true }, { k: "resident_id", label: "Resident (optional)", type: "resident", optional: true },
    { k: "purpose", label: "Purpose", type: "text", wide: true }, { k: "notes", label: "Notes", type: "text", optional: true }],
  actions: [
    { name: "process", label: "Process", from: ["pending"], sa: true, tone: "green" },
    { name: "void", label: "Void", from: ["pending", "processed"], sa: true, tone: "red", note: true, placeholder: "Void reason (required)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.agency_name}</span><span className={`font-mono text-[10px] uppercase ${r.direction === "inbound" ? "text-emerald-300" : "text-orange-300"}`}>{r.direction}</span><span className="font-mono text-[10px] text-nex-muted">{r.distribution_date}</span><span className="text-xs text-nex-muted truncate max-w-[220px]">{r.purpose}</span></>,
  amount: (r) => `${r.direction === "inbound" ? "+" : "−"}${money(r.amount)}`,
  title: (r) => `${r.agency_name} · ${r.purpose}`,
  fields: (r) => [["Agency type", r.agency_type], ["Direction", r.direction], ["Amount", money(r.amount)], ["Distribution date", r.distribution_date], ["Ref / check #", r.ref_number],
    ["Resident", r.resident_name], ["Processed", r.processed_at && `${r.processed_by?.name} · ${r.processed_at.slice(0, 10)}`], ["Notes", r.notes]],
};
export default function FinAgencyDistributionsContent() { return <WorkflowContent cfg={CFG} />; }
