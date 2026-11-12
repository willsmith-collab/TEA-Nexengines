import React from "react";
import { money } from "@/lib/financeApi";
import { Chip } from "@/components/nds/windows/finance/parts";

const K = [["gross", "Gross"], ["cm", "PACT"], ["rent", "Rent"], ["savings", "Sav"], ["cash", "Cash"]];
const ACT = { match: ["blue", "Re-placed"], create: ["green", "Logged"], void: ["red", "Voided"], retire: ["grey", "Closed"], leave: ["yellow", "Left as is"], unfix: ["orange", "Week fix undone"] };
const BAL = [["checking", "Cash in Hand"], ["savings", "Savings"], ["escrow", "Rent"], ["program_fee", "PACT Fee"]];

const Cell = ({ a, b }) => (
  <td className={`p-1.5 text-right font-mono ${Math.abs((a || 0) - (b || 0)) >= 0.005 ? "text-amber-200" : "text-nex-muted"}`}>
    {money(a)}{Math.abs((a || 0) - (b || 0)) >= 0.005 && <div className="text-[10px] text-red-300 line-through">{money(b)}</div>}
  </td>
);

/** Old portal (top) vs new portal now (struck through) per Friday, then every paycheck / ledger step the sync will take. */
export function OldPortalPreview({ p, totals, match }) {
  const after = (k) => (match && totals && k === "checking" ? totals["RES CASH"] ?? p.balances_after[k] : match && totals && k === "savings" ? totals["SAVINGS BUCKET"] ?? p.balances_after[k] : p.balances_after[k]);
  return (
    <div className="space-y-4" data-testid="oldportal-preview">
      <p className="text-xs text-nex-silver" data-testid="oldportal-differing">{p.differing} of {p.weeks.length} weeks differ through {p.cutover}. Gold = old portal (what it will become), struck red = new portal now.</p>
      {p.warnings?.length > 0 && (
        <div className="border border-red-400/40 bg-red-500/[0.06] rounded-sm p-3 text-xs text-red-200 space-y-1" data-testid="oldportal-warnings">
          <b>The new portal has pay the old portal doesn't — these weeks would be wiped to $0:</b>
          {p.warnings.map((w) => <div key={w.week} data-testid={`oldportal-warning-${w.week}`}>Week ending {w.week}{w.invoices.length ? ` · invoice ${w.invoices.filter(Boolean).map((n) => `#${n}`).join(", ")}` : ""}</div>)}
          <div className="text-nex-muted">If the new portal had already taken over, set the switch-over date to the Friday before the first of these.</div>
        </div>
      )}
      <div className="overflow-x-auto border border-white/10 rounded-sm">
        <table className="w-full text-xs">
          <thead className="text-nex-muted font-mono text-[10px] uppercase"><tr><th className="text-left p-1.5">Friday</th>{K.map(([, l]) => <th key={l} className="text-right p-1.5">{l}</th>)}</tr></thead>
          <tbody>{p.weeks.map((w) => (
            <tr key={w.week} className={`border-t border-white/5 ${w.differs ? "bg-amber-500/[0.04]" : ""}`} data-testid={`oldportal-diff-${w.week}`}>
              <td className="p-1.5 whitespace-nowrap">{w.week} <span className="text-[10px] text-nex-muted">{w.old.status}</span></td>
              {K.map(([k]) => <Cell key={k} a={w.old[k]} b={w.new[k]} />)}
            </tr>))}</tbody>
        </table>
      </div>
      <div className="space-y-1" data-testid="oldportal-steps">
        <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-nex-gold">What changes · {Object.entries(p.counts).filter(([, n]) => n).map(([k, n]) => `${n} ${ACT[k][1].toLowerCase()}`).join(" · ")}</div>
        {p.steps.map((s, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2 text-[11px] text-nex-muted" data-testid={`oldportal-step-${i}`}>
            <Chip tone={ACT[s.action][0]}>{ACT[s.action][1]}</Chip>
            {s.action === "unfix" ? <span>{money(s.amount)} {s.bucket} · week {s.week} · {s.why}</span>
              : <span>{s.employer || "Paycheck"} {s.invoice ? `#${s.invoice}` : ""} · {money(s.gross ?? 0)}{s.from_week ? ` · was week ${s.from_week}` : ""}{s.week ? ` → week ${s.week}` : ""}{s.why ? ` · ${s.why}` : ""}</span>}
          </div>))}
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2" data-testid="oldportal-balances">
        {BAL.map(([k, l]) => (
          <div key={k} className="border border-white/10 rounded-sm p-2 text-xs">
            <div className="text-nex-muted">{l}</div>
            <div className="font-mono text-nex-silver">{money(p.balances_now[k])} → <span className="text-nex-gold">{money(after(k))}</span></div>
          </div>))}
      </div>
      {totals && <p className="text-[11px] text-nex-muted" data-testid="oldportal-old-totals">Old portal totals{totals.generated ? ` (as of ${totals.generated})` : ""}: Cash {money(totals["RES CASH"] || 0)} · Savings {money(totals["SAVINGS BUCKET"] || 0)} · Loan accrual {money(totals["LOAN ACCRUAL"] || 0)}. Line of Credit now {money(p.line_of_credit_now || 0)} — it is recalculated from the old weeks after the sync.</p>}
    </div>
  );
}
