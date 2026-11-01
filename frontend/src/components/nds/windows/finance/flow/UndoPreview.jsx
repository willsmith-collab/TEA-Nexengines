import React from "react";
import { money } from "@/lib/financeApi";

const NAMES = { escrow: "Rent", program_fee: "PACT Fee", checking: "Cash in Hand", savings: "Savings", loan: "Line of Credit", payroll: "Gross pay", overhead: "Agency overhead" };
const sign = (r) => `${r.direction === "credit" ? "+" : "−"}${money(r.amount)}`;

function WeekBox({ label, x, testid }) {
  if (!x) return null;
  return (
    <div className="p-2 rounded-sm border border-white/10 text-[11px] font-mono space-y-0.5" data-testid={testid}>
      <div className="nds-label-dim text-[9px]">{label}</div>
      <div>Rent {money(x.rent_paid)} settled · {money(x.rent_pending)} pending</div>
      <div>PACT Fee {money(x.cm_paid)} settled · {money(x.cm_pending)} pending</div>
      <div className="text-nex-muted">Behind to date · rent {money(x.rent_balance)} · PACT Fee {money(x.cm_balance)} · LOC balance {money(x.loc_balance)}</div>
    </div>
  );
}

/** Every counter-entry the undo will post, and the before / after of each bucket and the week. Nothing posts here. */
export function UndoPreview({ p, onToggleMove, onToggleFix }) {
  return (
    <div className="space-y-3 text-xs" data-testid="undo-preview">
      <div className="p-2 rounded-sm border border-sky-400/30 bg-sky-500/[0.05]" data-testid="undo-preview-invoice">
        Re-link to invoice <span className="font-mono">#{p.invoice.number}</span> ({p.invoice.period_start} → {p.invoice.period_end}) · pay {money(p.invoice.line_pay)} · week shows Awaiting employer · Rent {money(p.invoice.rent_pending)} pending · PACT Fee {money(p.invoice.cm_pending)} pending
      </div>
      <div data-testid="undo-preview-void"><div className="nds-label-dim text-[9px]">1 · Void the self-logged paycheck</div>
        <div className="font-mono">{p.paycheck.employer || "Paycheck"} · {money(p.paycheck.gross_amount)} · period ending {p.paycheck.pay_period_end}</div>
        {p.counters.map((c) => <div key={c.of} className="font-mono text-nex-muted" data-testid={`undo-counter-${c.of.slice(0, 8)}`}>{sign(c)} {NAMES[c.bucket] || c.bucket} · {c.label}</div>)}
        {!p.counters.length && <div className="text-nex-muted">It posted nothing to the ledger, so nothing to reverse.</div>}</div>
      <div data-testid="undo-preview-reverts"><div className="nds-label-dim text-[9px]">2 · Revert typed Rent / PACT Fee fixes</div>
        {p.reverts.length ? p.reverts.map((f) => (
          <label key={f.fix_id} className="flex items-start gap-2 cursor-pointer" data-testid={`undo-revert-${f.fix_id.slice(0, 8)}`}>
            <input type="checkbox" checked={f.included} onChange={() => onToggleFix(f.fix_id)} data-testid={`undo-revert-toggle-${f.fix_id.slice(0, 8)}`} className="mt-0.5 accent-[#c9a961]" />
            <span className="font-mono text-nex-muted">{f.field.replace("_", " ")} {money(f.delta)} typed by {f.by || "—"} on {new Date(f.at).toLocaleString()} “{f.note}” · counter {f.rows.map((r) => `${r.direction === "credit" ? "−" : "+"}${money(r.amount)} ${NAMES[r.bucket]}`).join(", ")}
              {f.warn && <span className="block text-amber-200">{f.warn}</span>}</span></label>)) : <div className="text-nex-muted">No typed fixes on this week.</div>}</div>
      <div data-testid="undo-preview-moves"><div className="nds-label-dim text-[9px]">3 · Cash and Savings moves (include only if funded by this paycheck)</div>
        {p.moves.length ? p.moves.map((m) => (
          <label key={m.fix_id} className="flex items-start gap-2 cursor-pointer" data-testid={`undo-move-${m.fix_id.slice(0, 8)}`}>
            <input type="checkbox" checked={m.included} onChange={() => onToggleMove(m.fix_id)} data-testid={`undo-move-toggle-${m.fix_id.slice(0, 8)}`} className="mt-0.5 accent-[#c9a961]" />
            <span>{money(m.amount)} {NAMES[m.from]} → {NAMES[m.to]} · week ending {m.week} · “{m.note}” · <span className={m.funded ? "text-amber-200" : "text-nex-muted"}>{m.funded_text}</span></span></label>)) : <div className="text-nex-muted">No later Cash in Hand or Savings moves.</div>}</div>
      {p.statement_lines.length > 0 && <div data-testid="undo-preview-statement"><div className="nds-label-dim text-[9px]">4 · Statement lines from this self-log (taken out of the report, restorable)</div>
        {p.statement_lines.map((s) => <div key={`${s.statement_id}-${s.n}`} className="font-mono text-nex-muted">{s.month} · line {s.n} · {s.kind === "rent" ? "Rent" : "PACT Fee"} {money(s.amount)} · {s.date} · #{s.reference}</div>)}</div>}
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2" data-testid="undo-preview-balances">
        {Object.entries(p.balances).map(([k, b]) => <div key={k} className="p-2 rounded-sm border border-white/10" data-testid={`undo-balance-${k}`}><div className="nds-label-dim text-[9px]">{b.label}</div>
          <div className="font-mono">{money(b.before)} → <span className={b.after < 0 ? "text-red-300" : "text-nex-silver"}>{money(b.after)}</span></div></div>)}
        <div className="p-2 rounded-sm border border-white/10" data-testid="undo-balance-loc-board"><div className="nds-label-dim text-[9px]">Line of Credit (board)</div><div className="font-mono">{money(p.line_of_credit.before)} → {money(p.line_of_credit.after)}</div></div>
      </div>
      <div className="grid sm:grid-cols-2 gap-2"><WeekBox label="Week now" x={p.week_before} testid="undo-week-before" /><WeekBox label="Week after" x={p.week_after} testid="undo-week-after" /></div>
    </div>
  );
}
