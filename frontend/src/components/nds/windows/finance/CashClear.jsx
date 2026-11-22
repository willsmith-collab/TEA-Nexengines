import React, { useState } from "react";
import { CheckCircle2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { when } from "@/components/nds/windows/finance/parts";

const NOTE = "Paid out of the old portal";

/** Approved paycheck whose Cash in Hand isn't accounted for yet (not on the register, not reconciled elsewhere). */
export const needsCash = (pc) => pc.status === "verified" && (pc.no_cash || !pc.cash_registered) && !pc.archived && !pc.cash_cleared;

const clear = async (ids, onDone) => {
  try {
    const d = await finApi.post("/paychecks/clear-cash", { ids, note: NOTE });
    toast.success(`${d.cleared.length} reconciled · Petty Cash not touched${d.skipped.length ? ` · ${d.skipped.length} skipped` : ""}`);
    onDone?.();
  } catch (e) { toast.error(finErr(e)); }
};

/** Green pill next to Hand Out Cash: reconciles one paycheck without touching Petty Cash. */
export function ReconciledPill({ pc, onDone }) {
  const [busy, setBusy] = useState(false);
  return (
    <button type="button" disabled={busy} data-testid={`fin-paycheck-reconcile-${pc.id}`} title="Already paid (e.g. out of the old portal) · clears this warning, Petty Cash is not touched"
      onClick={async () => { if (!window.confirm("Mark reconciled? Use this when the cash was already paid (e.g. out of the old portal). Petty Cash won't change.")) return; setBusy(true); await clear([pc.id], onDone); setBusy(false); }}
      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full border border-emerald-400/60 bg-emerald-500/10 text-emerald-300 font-mono text-[9px] tracking-[0.18em] uppercase hover:bg-emerald-500/25 transition-colors">
      <CheckCircle2 className="h-3 w-3" /> Reconciled
    </button>
  );
}

export const ReconciledNote = ({ pc }) => (
  <div data-testid={`fin-paycheck-reconciled-${pc.id}`} className="inline-flex items-center gap-1.5 text-[11px] text-emerald-300">
    <CheckCircle2 className="h-3.5 w-3.5" /> Reconciled · {pc.cash_cleared.note} · {pc.cash_cleared.by?.name || "—"} · {when(pc.cash_cleared.at)} · Petty Cash not touched
  </div>
);

/** Bulk: reconcile every checked paycheck at once. */
export function CashClearBar({ ids, onDone, testid = "fin-cash-clear-bar" }) {
  const [busy, setBusy] = useState(false);
  if (!ids.length) return null;
  return (
    <div data-testid={testid} className="flex flex-wrap items-center gap-3 px-3 py-2 border border-emerald-400/40 bg-emerald-500/5 rounded-sm">
      <span className="text-[11px] text-emerald-200">{ids.length} checked · already paid outside the new Petty Cash</span>
      <button type="button" disabled={busy} data-testid={`${testid}-go`}
        onClick={async () => { if (!window.confirm(`Mark ${ids.length} paycheck${ids.length === 1 ? "" : "s"} reconciled (${NOTE})? Petty Cash won't change.`)) return; setBusy(true); await clear(ids, onDone); setBusy(false); }}
        className="inline-flex items-center gap-1 px-3 py-1 rounded-full border border-emerald-400/60 bg-emerald-500/15 text-emerald-200 font-mono text-[10px] tracking-[0.18em] uppercase hover:bg-emerald-500/30">
        <CheckCircle2 className="h-3 w-3" /> Mark all checked reconciled
      </button>
    </div>
  );
}
