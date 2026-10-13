import React from "react";
import { reApi, rePref, reWorkflowClient } from "@/lib/residentApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";

const CFG = {
  key: "room_assignments", api: "/sanctuary/room-assignments", client: reWorkflowClient, residentClient: reApi, pref: rePref, testid: "re-room", label: "Room assignment", plural: "room assignments",
  createSa: true, noLedger: true, noDocs: true,
  summaryTone: "blue", summaryText: (s) => `${s.count} active · ${s.vacant} vacant beds`,
  chips: { active: ["green", "Active"], ended: ["grey", "Ended"] },
  form: [{ k: "resident_id", label: "Resident", type: "resident" },
    { k: "property_id", label: "Property", type: "remote", path: "/sanctuary/properties?status=active", map: (p) => [p.id, `${p.property_name} · ${p.vacant_beds} vacant`] },
    { k: "room_label", label: "Room (e.g. Room 3A)", type: "text" }, { k: "move_in_date", label: "Move-in date", type: "date" }],
  actions: [{ name: "end", label: "End assignment", from: ["active"], sa: true, tone: "red", note: true, placeholder: "Move-out reason (required)" }],
  row: (r) => <><span className="text-nex-silver font-medium">{r.resident_name}</span><span className="text-xs text-nex-muted">{r.property_name} · {r.room_label}</span></>,
  amount: (r) => <span className="font-mono text-[10px] text-nex-muted">{r.move_in_date}{r.move_out_date ? ` → ${r.move_out_date}` : " → current"}</span>,
  title: (r) => `${r.resident_name} · ${r.room_label}`,
  fields: (r) => [["Resident", r.resident_name], ["Property", r.property_name], ["Room", r.room_label], ["Move-in", r.move_in_date], ["Move-out", r.move_out_date], ["Move-out reason", r.move_out_reason], ["Assigned by", r.assigned_by?.name]],
};
export default function ReRoomAssignmentsContent() { return <WorkflowContent cfg={CFG} />; }
