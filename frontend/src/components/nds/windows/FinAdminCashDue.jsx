import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { HandCoins } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";

export default function FinAdminCashDue() {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState("");
  const load = useCallback(() => finApi.get("/fin-admin/cash-due").then(setD).catch(() => setD({ rows: [], total: 0 })), []);
  useEffect(() => { load(); }, [load]);
  const pay = async (x) => {
    if (!window.confirm(`Hand out ${money(x.cash)} cash to ${x.name}? Petty Cash goes down by this amount.`)) return;
    setBusy(x.id);
    try { await finApi.post(`/fin-admin/hand-out/${x.id}`); toast.success(`${money(x.cash)} handed out from Petty Cash`); load(); } catch (e) { toast.error(finErr(e)); }
    setBusy("");
  };
  if (!d) return null;
  return (
    <div data-testid="fin-admin-cash-due" className="border border-white/10 rounded-sm p-4 space-y-2">
      <div className="flex flex-wrap items-baseline gap-2">
        <HandCoins className="h-4 w-4 text-emerald-300" />
        <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-nex-silver">Cash to hand out · Petty Cash</span>
        <span data-testid="fin-admin-cash-due-total" className="font-mono text-xs text-emerald-300">{money(d.total)} · {d.rows.length} waiting</span>
      </div>
      {d.rows.length === 0 ? <p className="text-xs text-nex-muted">Nobody is waiting for their Cash in Hand.</p> : (
        <ul className="divide-y divide-white/5">
          {d.rows.map((x) => (
            <li key={x.id} data-testid={`fin-admin-cash-due-row-${x.id}`} className="flex flex-wrap items-center gap-3 py-2">
              <span className="text-sm text-nex-silver min-w-[160px]">{x.name}</span>
              <span className="font-mono text-[10px] text-nex-muted flex-1 min-w-[180px]">{x.kind} · {x.employer || "—"} · {x.week}</span>
              <span className="font-mono text-sm text-emerald-300">{money(x.cash)}</span>
              <button type="button" disabled={!!busy} onClick={() => pay(x)} data-testid={`fin-admin-cash-due-pay-${x.id}`}
                className="px-3 py-1.5 border border-emerald-400/40 rounded-sm font-mono text-[10px] uppercase tracking-[0.16em] text-emerald-200 hover:border-emerald-300 disabled:opacity-40">
                {busy === x.id ? "Handing out…" : "Hand out cash"}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
