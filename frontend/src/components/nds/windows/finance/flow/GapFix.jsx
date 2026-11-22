import React, { useState } from "react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";

const Row = ({ label, a, b }) => (
  <div className="flex gap-2"><span className="w-28 text-nex-muted">{label}</span><span className="font-mono">{money(a)}</span><span className="text-nex-muted">→</span><span className="font-mono text-nex-gold">{money(b)}</span></div>
);

/** One resident, one week: accept the ledger value for the old-portal gap. Shows the exact effect first, then confirm. */
export function GapFix({ rid, week, onDone }) {
  const [pv, setPv] = useState(null);
  const [busy, setBusy] = useState(false);
  const call = async (confirm) => {
    setBusy(true);
    try {
      const d = await finApi.post("/ledger-diff/fix", { resident_id: rid, week, confirm });
      if (confirm) { toast.success(`Week ending ${week} fixed · ledger accepted`); setPv(null); onDone?.(); } else setPv(d);
    } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  if (!pv) return <button type="button" disabled={busy} onClick={() => call(false)} data-testid={`flow-duesr-gap-fix-${week}`} className="ml-2 px-2 py-0.5 border border-amber-400/60 text-amber-200 rounded-sm font-mono text-[9px] uppercase tracking-[0.15em] hover:bg-amber-400/10">{busy ? "…" : "Fix"}</button>;
  return (
    <div data-testid={`flow-duesr-gap-fix-preview-${week}`} className="mt-2 p-2.5 border border-amber-400/40 bg-amber-500/5 rounded-sm space-y-1 text-[11px] text-nex-silver normal-case">
      <div className="text-amber-200">Accept the ledger for the week ending {week}: Rent {money(pv.new_rent)} (old board {money(pv.old_rent)}) · PACT Fee {money(pv.new_cm)} (old board {money(pv.old_cm)}) · gap {money(pv.rent_gap)} + {money(pv.cm_gap)}</div>
      <Row label="Rent behind" a={pv.before.rent_behind} b={pv.after.rent_behind} />
      <Row label="PACT behind" a={pv.before.cm_behind} b={pv.after.cm_behind} />
      <Row label="Line of Credit" a={pv.before.line_of_credit} b={pv.after.line_of_credit} />
      <div className="flex gap-2 pt-1">
        <button type="button" disabled={busy} onClick={() => call(true)} data-testid={`flow-duesr-gap-fix-confirm-${week}`} className="px-2.5 py-1 border border-amber-400/70 text-amber-100 rounded-sm font-mono text-[10px] uppercase hover:bg-amber-400/15">{busy ? "Fixing…" : "Confirm fix"}</button>
        <button type="button" onClick={() => setPv(null)} data-testid={`flow-duesr-gap-fix-cancel-${week}`} className="px-2 py-1 font-mono text-[10px] uppercase text-nex-muted hover:text-nex-silver">Cancel</button>
      </div>
    </div>
  );
}
