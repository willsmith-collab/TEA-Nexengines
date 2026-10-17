import React from "react";
import { money } from "@/lib/financeApi";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";
import { HowToFix } from "@/components/nds/HowToFix";
import ClearinghouseLines, { varianceClass } from "@/components/nds/windows/finance/ClearinghouseLines";

const CFG = {
  key: "clearinghouse", api: "/clearinghouse", testid: "fin-ch", label: "Clearinghouse period", plural: "clearinghouse periods", refType: "clearinghouse", saOnly: true,
  summaryTone: (s) => (s.flagged > 0 ? "red" : "grey"), summaryText: (s) => `${s.open} open · ${s.flagged} flagged`,
  chips: { open: ["grey", "Open"], reconciled: ["green", "Reconciled"], flagged: ["red", "Flagged"], voided: ["darkgrey", "Voided"] },
  form: [{ k: "label", label: "Label", type: "text", wide: true }, { k: "period_start", label: "Period start", type: "date" }, { k: "period_end", label: "Period end", type: "date" },
    { k: "notes", label: "Notes", type: "text", optional: true, wide: true }],
  actions: [
    { name: "reconcile", label: "Mark reconciled", from: ["open", "flagged"], sa: true, tone: "green" },
    { name: "flag", label: "Flag", from: ["open"], sa: true, tone: "red", note: true, placeholder: "Flag reason (required)" },
    { name: "void", label: "Void", from: ["open", "flagged"], sa: true, tone: "red", note: true, placeholder: "Void reason (required)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{r.label}</span><span className="font-mono text-[10px] text-nex-muted">{r.period_start} → {r.period_end}</span><span className="text-xs text-nex-muted">{r.line_items.length} line(s)</span></>,
  amount: (r) => <span className={varianceClass(r.total_variance)}>{money(r.total_received)} / {money(r.total_expected)} · Δ {money(r.total_variance)}</span>,
  title: (r) => r.label,
  fields: (r) => [["Period", `${r.period_start} → ${r.period_end}`], ["Expected", money(r.total_expected)], ["Received", money(r.total_received)],
    ["Variance", <span key="v" data-testid="fin-ch-variance" className={varianceClass(r.total_variance)}>{money(r.total_variance)}</span>],
    ["Reconciled", r.reconciled_at && `${r.reconciled_by?.name} · ${r.reconciled_at.slice(0, 10)}`], ["Flag reason", r.flag_reason],
    ["How to fix", r.status === "flagged" && <HowToFix key="fix" code="clearinghouse_flagged" testid="fix-clearinghouse" details={`${r.label}: ${r.flag_reason || ""} · variance ${r.total_variance}`} />], ["Notes", r.notes]],
  Extra: ({ rec, reload }) => <ClearinghouseLines key={`${rec.id}-${rec.status}-${rec.history.length}`} rec={rec} reload={reload} />,
};
export default function FinClearinghouseContent() { return <WorkflowContent cfg={CFG} />; }
