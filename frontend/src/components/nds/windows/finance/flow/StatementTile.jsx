import React, { useState } from "react";
import { FileText, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";

/** Financial Statement PDF for a bank, lender or investor · follows the Finance Report's month / week / all time. */
export function StatementTile({ d, params }) {
  const [busy, setBusy] = useState(false);
  const [ai, setAi] = useState(true);
  const label = d.kind === "all" ? "All time" : d.kind === "week" ? `Week ending ${d.date_to}` : d.label;
  const go = () => {
    setBusy(true);
    finApi.download("/flow/statement-pdf", { ...params, ai }, `TEA_Financial_Statement_${String(label).replace(/\W+/g, "_")}.pdf`)
      .then(() => toast.success("Financial statement downloaded"))
      .catch((e) => toast.error(finErr(e))).finally(() => setBusy(false));
  };
  return (
    <div className="p-5 rounded-md border border-emerald-400/30 bg-emerald-400/[0.04] flex items-center gap-4 sm:col-span-2" data-testid="flow-statement-tile">
      <FileText className="h-6 w-6 text-emerald-300 shrink-0" />
      <div className="flex-1 min-w-0">
        <div className="text-nex-silver font-semibold">Financial statement · PDF for a bank or investor</div>
        <div className="text-xs text-nex-muted">{label} vs the period before · summary, income and expenses, program activity, cash position · no resident names</div>
        <label className="mt-1.5 flex items-center gap-2 text-[11px] text-nex-silver"><input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} data-testid="flow-statement-ai" /> Include written executive summary</label>
      </div>
      <button type="button" onClick={go} disabled={busy} data-testid="flow-statement-pdf"
        className="px-4 py-2 rounded-sm bg-emerald-400/15 border border-emerald-400/40 text-emerald-200 text-xs font-mono uppercase tracking-wider hover:bg-emerald-400/25 inline-flex items-center gap-2">
        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileText className="h-3.5 w-3.5" />}{busy ? (ai ? "Writing…" : "Building…") : "Download PDF"}</button>
    </div>
  );
}
