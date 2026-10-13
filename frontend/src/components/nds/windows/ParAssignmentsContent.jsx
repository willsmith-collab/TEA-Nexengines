import React from "react";
import { parApi, parPref, typeLabel } from "@/lib/partnerApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const CFG = {
  key: "assignments", api: "/assignments", client: parApi, pref: parPref, testid: "par-asg", label: "Assignment", plural: "assignments",
  saOnly: true, noLedger: true, noDocs: true,
  summaryTone: "green", summaryText: (s) => `${s.count} active`,
  chips: { active: ["green", "Active"], ended: ["grey", "Ended"] },
  form: [{ k: "partner_id", label: "Partner", type: "partner" }, { k: "resident_id", label: "Resident (blank = program-wide)", type: "resident", optional: true },
    { k: "end_date", label: "End date (optional)", type: "date", optional: true }, { k: "notes", label: "Notes", type: "text", optional: true, wide: true }],
  actions: [{ name: "end", label: "End assignment", from: ["active"], sa: true, tone: "red" }],
  row: (r) => <><span className="text-nex-silver font-medium">{r.partner_name}</span><span className="font-mono text-[10px] uppercase text-nex-muted">{typeLabel(r.partner_type)}</span><span className="text-xs text-nex-muted">→ {r.resident_id ? r.resident_name : "Program-wide"}</span></>,
  amount: (r) => <span className="font-mono text-[10px] text-nex-muted">{r.assigned_at.slice(0, 10)}{r.end_date ? ` → ${r.end_date}` : ""}</span>,
  title: (r) => `${r.partner_name} → ${r.resident_id ? r.resident_name : "Program-wide"}`,
  fields: (r) => [["Partner", r.partner_name], ["Type", typeLabel(r.partner_type)], ["Resident", r.resident_id ? r.resident_name : "Program-wide"], ["Assigned", `${r.assigned_by?.name} · ${r.assigned_at.slice(0, 10)}`], ["End date", r.end_date], ["Notes", r.notes]],
};
export default function ParAssignmentsContent() { return <WorkflowContent cfg={CFG} />; }
