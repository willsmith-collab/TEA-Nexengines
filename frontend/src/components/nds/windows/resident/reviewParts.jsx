import React from "react";
import { Pill } from "@/components/nds/windows/resident/ui";

const COUNT_LABELS = [["notes", "Notes"], ["demerits", "Demerits"], ["demerit_points", "Points"], ["incidents", "Incidents"],
  ["incident_notes", "Incident notes"], ["pillar_answers", "Pillar answers"], ["homework_verified", "Homework verified"],
  ["homework_overdue", "Homework overdue"], ["restitution", "Restitution $"], ["memos", "Memos"], ["shifts_scheduled", "Shifts"],
  ["paychecks", "Paychecks"], ["gross_income", "Gross $"], ["savings_change", "Savings change $"], ["savings_balance", "Savings $"],
  ["checking_balance", "Checking $"], ["check_ins_missed", "Missed check-ins"], ["appointments", "Appointments"], ["documents_added", "Documents"]];

export function ReviewSummary({ text, testid }) {
  return (
    <div data-testid={testid} className="space-y-2 text-sm text-nex-silver leading-relaxed">
      {text.replace(/\*\*/g, "").split(/\n+/).filter((p) => p.trim()).map((p, i) => {
        const m = p.match(/^(Overall read|Work & schedule|Money & savings|Conduct|Notes highlights|Watch items):\s*/i);
        if (m) return <p key={i} className="pt-1"><span className="font-mono text-[10px] tracking-[0.16em] uppercase text-nex-gold">{m[1]}</span> {p.slice(m[0].length)}</p>;
        const b = p.match(/^\s*-\s+/);
        return <p key={i} className={b ? "pl-4 -indent-2 text-[13px]" : ""}>{b ? `• ${p.slice(b[0].length)}` : p}</p>;
      })}
    </div>
  );
}

export function ReviewCounts({ counts }) {
  const items = COUNT_LABELS.filter(([k]) => counts?.[k]);
  if (!items.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map(([k, l]) => <Pill key={k} tone="dim">{l} · {counts[k]}</Pill>)}
    </div>
  );
}

export function ReviewCard({ r }) {
  return (
    <li data-testid={`review-${r.id}`} className="p-4 border border-white/10 rounded-sm space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-nex-muted">
        <Pill tone="gold">Last {r.days} days</Pill>
        <span>{new Date(r.reviewed_at).toLocaleString()}</span>
        <span>· {r.reviewed_by?.name || "—"}</span>
        {r.legacy_import && <Pill tone="dim">Old platform</Pill>}
      </div>
      <ReviewSummary text={r.summary} testid={`review-${r.id}-summary`} />
      <ReviewCounts counts={r.counts} />
      {r.note && <p className="text-xs text-nex-chrome border-l-2 border-nex-gold/40 pl-2">Staff note: {r.note}</p>}
    </li>
  );
}
