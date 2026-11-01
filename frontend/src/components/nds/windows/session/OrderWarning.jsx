import React from "react";
import { money } from "@/lib/financeApi";
import { field } from "@/components/nds/windows/finance/parts";

export const letters = (s) => ((s || "").match(/\p{L}/gu) || []).length;

const num = (v) => Number(v) || 0;

/** Amber warning: the split skips the payment order but adds up. Normal order shown next to the chosen placement. */
export function OrderWarning({ warn, split, normal, keys, anyway, setAnyway, note, setNote, onNormal, isSuper }) {
  const n = letters(note);
  return (
    <div data-testid="ss-pc-order-warning" className="space-y-2 p-3 border border-amber-400/50 bg-amber-500/[0.06] rounded-sm text-[11px]">
      <div className="text-amber-200 font-medium">Out of the normal order · PACT Fee → Rent → Line of Credit → Cash in Hand</div>
      <ul className="space-y-0.5 text-amber-200/90" data-testid="ss-pc-order-skipped">{warn.map((w) => <li key={w}>Skipped: {w}</li>)}</ul>
      <table className="w-full max-w-md font-mono text-[10px]" data-testid="ss-pc-order-compare">
        <thead><tr className="text-nex-muted"><th className="text-left font-normal">Step</th><th className="text-right font-normal">You placed</th><th className="text-right font-normal">Normal order</th></tr></thead>
        <tbody>{keys.filter(([k]) => num(split[k]) || num(normal[k])).map(([k, label]) => (
          <tr key={k} className={Math.abs(num(split[k]) - num(normal[k])) > 0.004 ? "text-amber-200" : "text-nex-muted"} data-testid={`ss-pc-order-row-${k}`}>
            <td>{label}</td><td className="text-right">{money(num(split[k]))}</td><td className="text-right">{money(num(normal[k]))}</td></tr>))}</tbody>
      </table>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={onNormal} data-testid="ss-pc-use-normal" className="px-3 py-1.5 rounded-sm bg-nex-gold text-black font-mono text-[10px] uppercase tracking-[0.14em]">Use normal order</button>
        {!anyway && <button type="button" onClick={() => setAnyway(true)} data-testid="ss-pc-log-anyway" className="px-3 py-1.5 rounded-sm border border-amber-400/60 text-amber-200 font-mono text-[10px] uppercase tracking-[0.14em]">Log anyway</button>}
        {isSuper && !anyway && <span className="text-nex-muted">Super admin · a note is optional (without one it stays in the Problems Inbox)</span>}
      </div>
      {anyway && <label className="block space-y-1">
        <span className="nds-label-dim text-[9px]">Reason for skipping the order (staff only · at least 5 letters)</span>
        <input autoFocus value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Resident asked to pay LOC first this week" data-testid="ss-pc-order-note" className={`${field} w-full`} />
        <span data-testid="ss-pc-order-note-count" className={n >= 5 ? "text-emerald-300" : "text-nex-muted"}>{n >= 5 ? "Reason OK" : `${n}/5 letters`}</span>
      </label>}
    </div>
  );
}
