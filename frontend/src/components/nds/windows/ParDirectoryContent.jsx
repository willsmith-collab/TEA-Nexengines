import React from "react";
import { parApi, parPref, PARTNER_TYPES, typeLabel } from "@/lib/partnerApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";
import { when } from "@/components/nds/windows/finance/parts";
import { InviteBox, PartnerAssignmentsTab, PartnerPermissionsTab } from "@/components/nds/windows/partner/PartnerTabs";

const CFG = {
  key: "directory", api: "/partners", client: parApi, pref: parPref, testid: "par-dir", label: "Partner", plural: "partners",
  saOnly: true, noLedger: true, noDocs: true, tabLabels: { details: "Profile", history: "Activity Log" },
  extraTabs: [["assignments", "Assignments", PartnerAssignmentsTab], ["permissions", "Permissions", PartnerPermissionsTab]],
  summaryTone: "yellow", summaryText: (s) => `${s.count} pending invite${s.count === 1 ? "" : "s"}`,
  chips: { pending: ["yellow", "Pending"], active: ["green", "Active"], inactive: ["grey", "Inactive"] },
  form: [{ k: "first_name", label: "First name", type: "text" }, { k: "last_name", label: "Last name", type: "text" }, { k: "email", label: "Email", type: "email" },
    { k: "type", label: "Partner type", type: "select", options: PARTNER_TYPES }, { k: "phone", label: "Phone", type: "text", optional: true },
    { k: "organization", label: "Organization", type: "text", optional: true }, { k: "notes", label: "Notes", type: "text", optional: true, wide: true }],
  actions: [
    { name: "activate", label: "Activate", from: ["pending", "inactive"], sa: true, tone: "green" },
    { name: "deactivate", label: "Deactivate", from: ["pending", "active"], sa: true, tone: "red" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.first_name} {r.last_name}</span><span className="font-mono text-[10px] uppercase text-nex-muted">{typeLabel(r.type)}</span><span className="text-xs text-nex-muted truncate max-w-[200px]">{r.organization || r.email}</span></>,
  amount: (r) => <span className="text-xs text-nex-muted">{r.last_login_at ? `last login ${r.last_login_at.slice(0, 10)}` : "never logged in"}</span>,
  title: (r) => `${r.first_name} ${r.last_name}`,
  fields: (r) => [["Email", r.email], ["Phone", r.phone], ["Type", typeLabel(r.type)], ["Organization", r.organization], ["Invite sent", r.invite_sent_at && when(r.invite_sent_at)], ["Last login", r.last_login_at && when(r.last_login_at)], ["Notes", r.notes]],
  Extra: ({ rec, reload }) => <InviteBox rec={rec} reload={reload} />,
};
export default function ParDirectoryContent() { return <WorkflowContent cfg={CFG} />; }
