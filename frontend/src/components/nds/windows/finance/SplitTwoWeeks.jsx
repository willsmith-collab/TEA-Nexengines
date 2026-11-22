import React, { useState } from "react";
import { CalendarRange } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";

/** A 2-week check logged as one week: split the invoice line in half so each pay week gets its own Rent / PACT / Cash in Hand. */
export function SplitTwoWeeks({ pc, onDone }) {
  const [busy, setBusy] = useState(false);
  const go = async () => {
    const half = Math.round((pc.gross_amount || 0) * 50) / 100;
    if (!window.confirm(`Split this ${money(pc.gross_amount)} check into 2 weeks?\n\n${money(half)} counts in the previous pay week and the rest in this one, each with its own Rent, PACT Fee and Cash in Hand. The invoice total doesn't change and no money moves.`)) return;
    setBusy(true);
    try {
      const d = await finApi.post(`/invoice-lines/${pc.invoice_line_id}/split-two-weeks`);
      toast.success(`Split · ${money(d.halves[0])} week of ${d.weeks[0]} + ${money(d.halves[1])} week of ${d.weeks[1]}`);
      onDone?.();
    } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <button type="button" disabled={busy} onClick={go} data-testid={`fin-paycheck-split-two-weeks-${pc.id}`} title="This check covers 2 weeks of work"
      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-amber-400/50 text-amber-200 font-mono text-[9px] tracking-[0.16em] uppercase hover:bg-amber-500/15 transition-colors disabled:opacity-50">
      <CalendarRange className="h-3 w-3" /> {busy ? "Splitting…" : "Split into 2 weeks"}
    </button>
  );
}
