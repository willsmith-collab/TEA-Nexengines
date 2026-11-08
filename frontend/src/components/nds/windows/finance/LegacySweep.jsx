import React, { useState } from "react";
import { History } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnGreen, Loading } from "@/components/nds/windows/finance/parts";

/** Super admin: labor invoices on the old site that never reached this one, with one-tap import. */
export default function LegacySweep({ onDone }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const scan = async () => { setOpen(true); setData(null); try { setData(await finApi.get("/legacy-sweep")); } catch (e) { toast.error(finErr(e)); setOpen(false); } };
  const pull = async (ids) => {
    setBusy(true);
    try { const r = await finApi.post("/legacy-sweep/import", { ids }); toast.success(`Imported ${r.imported.join(", ")}`); onDone(); await scan(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  if (!open) return <button type="button" onClick={scan} data-testid="fin-inv-legacy-sweep" className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-amber-400/50 text-amber-200 rounded-sm font-mono text-[10px] uppercase tracking-[0.16em] hover:bg-amber-400/10 transition-colors"><History className="h-3 w-3" /> Old-portal sweep</button>;
  return (
    <div data-testid="fin-inv-legacy-panel" className="w-full p-3 border border-amber-400/30 rounded-sm space-y-2 bg-amber-500/[0.04]">
      <div className="flex items-center gap-2">
        <span className="text-sm text-amber-200">Old-portal sweep</span>
        {data && <span data-testid="fin-inv-legacy-summary" className="font-mono text-[10px] text-nex-muted">{data.old_total} labor invoices on the old site · {data.missing.length} not here</span>}
        {data?.missing.length > 1 && <button type="button" disabled={busy} onClick={() => pull(data.missing.map((x) => x.id))} data-testid="fin-inv-legacy-import-all" className={`${btnGreen} ml-auto`}>Import all</button>}
        <button type="button" onClick={() => setOpen(false)} data-testid="fin-inv-legacy-close" className={`font-mono text-[10px] uppercase text-nex-muted ${data?.missing.length > 1 ? "" : "ml-auto"}`}>Close</button>
      </div>
      {!data ? <Loading testid="fin-inv-legacy-loading" label="Checking the old site…" />
        : !data.missing.length ? <p data-testid="fin-inv-legacy-clean" className="text-[12px] text-emerald-300">Every old-site labor invoice is here.</p>
        : <ul className="space-y-1">{data.missing.map((x) => (
          <li key={x.id} data-testid={`fin-inv-legacy-${x.invoice_number}`} className="flex flex-wrap items-center gap-3 text-[12px] text-nex-silver">
            <span className="font-mono">#{x.invoice_number}</span><span>{x.vendor_name}</span>
            <span className="font-mono text-[10px] text-nex-muted">{x.period_start} → {x.period_end} · {x.lines} residents · made {String(x.created_at).slice(0, 10)} · {x.status}</span>
            <span className="font-mono text-nex-gold">{money(Number(x.total))}</span>
            <button type="button" disabled={busy} onClick={() => pull([x.id])} data-testid={`fin-inv-legacy-import-${x.invoice_number}`} className={`${btnGold} ml-auto`}>Import</button>
          </li>))}</ul>}
    </div>
  );
}
