import React from "react";
import { money } from "@/lib/financeApi";
import { Chip, field } from "@/components/nds/windows/finance/parts";

const COLS = [["gross", "Gross"], ["cm", "PACT Fee"], ["rent", "Rent"], ["savings", "Savings"], ["cash", "Net cash"]];
const TONE = { settled: "green", awaiting: "yellow", arrears: "red" };

/** The weeks read from the old-portal PDF, one row per invoice line; every number can be corrected before comparing. */
export function OldPortalGrid({ weeks, setWeeks, cutover }) {
  const edit = (wi, ii, k, v) => setWeeks(weeks.map((w, a) => (a !== wi ? w : { ...w, invoices: w.invoices.map((x, b) => (b !== ii ? x : { ...x, [k]: v })) })));
  return (
    <div className="overflow-x-auto border border-white/10 rounded-sm" data-testid="oldportal-grid">
      <table className="w-full text-xs">
        <thead className="text-nex-muted font-mono text-[10px] uppercase tracking-[0.14em]">
          <tr><th className="text-left p-2">Friday</th><th className="text-left p-2">Invoice</th>{COLS.map(([, l]) => <th key={l} className="text-right p-2">{l}</th>)}</tr>
        </thead>
        <tbody>
          {weeks.map((w, wi) => {
            const after = cutover && w.week > cutover;
            const rows = w.invoices.length ? w.invoices : [null];
            return rows.map((x, ii) => (
              <tr key={`${w.week}-${ii}`} className={`border-t border-white/5 ${after ? "opacity-40" : ""}`} data-testid={`oldportal-row-${w.week}-${ii}`}>
                <td className="p-2 whitespace-nowrap">{ii === 0 && <>{w.week} <Chip tone={TONE[w.status] || "grey"}>{w.status}</Chip></>}</td>
                <td className="p-2 font-mono">{x ? `#${x.number}${x.pending ? " · pending" : ""}` : <span className="text-nex-muted">no pay · arrears</span>}</td>
                {COLS.map(([k]) => (
                  <td key={k} className="p-1 text-right">
                    {x ? <input type="number" step="0.01" value={x[k]} onChange={(e) => edit(wi, ii, k, e.target.value)} disabled={after}
                      data-testid={`oldportal-edit-${w.week}-${ii}-${k}`} className={`${field} w-24 text-right py-1 px-2 text-xs`} /> : <span className="text-nex-muted">{money(0)}</span>}
                  </td>
                ))}
              </tr>
            ));
          })}
        </tbody>
      </table>
    </div>
  );
}
