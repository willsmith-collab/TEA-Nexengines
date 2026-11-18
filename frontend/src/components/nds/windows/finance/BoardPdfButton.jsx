import React, { useState } from "react";
import { FileDown } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";

/** Downloads an all-time PDF copy of a finance board. */
export function BoardPdfButton({ path, filename, testid }) {
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { await finApi.download(path, {}, filename); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <button type="button" onClick={go} disabled={busy} data-testid={testid} title="Download the whole board as a PDF (all time)"
      className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-nex-gold/50 text-nex-gold font-mono text-[10px] uppercase tracking-[0.16em] hover:bg-nex-gold/10 transition-colors disabled:opacity-50">
      <FileDown className="h-3.5 w-3.5" /> {busy ? "Building PDF…" : "Download PDF"}
    </button>
  );
}
