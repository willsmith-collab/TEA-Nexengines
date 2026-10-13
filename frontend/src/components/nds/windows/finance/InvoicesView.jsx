import React, { useState } from "react";
import { Plus, RotateCw } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { btnGold, Chip, Empty, ErrorBox, INVOICE_CHIP, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import InvoiceActions from "@/components/nds/windows/finance/InvoiceActions";
import InvoiceForm from "@/components/nds/windows/finance/InvoiceForm";

export function InvoiceRow({ inv, onOpen, onChanged }) {
  const [tone, label] = INVOICE_CHIP[inv.status];
  return (
    <li data-testid={`fin-inv-row-${inv.id}`} onClick={() => onOpen(inv.id)} className="px-5 py-3 space-y-2 cursor-pointer hover:bg-nex-gold/5 transition-colors">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-nex-silver font-medium truncate max-w-[200px]">{inv.vendor_name}</span>
        <span className="font-mono text-[10px] text-nex-muted">{inv.invoice_number}</span>
        <span className="font-mono text-[10px] text-nex-muted">{inv.period_start} → {inv.period_end}</span>
        <Chip tone={tone} data-testid={`fin-inv-status-${inv.id}`}>{label}</Chip>
        <span className="ml-auto text-right">
          <span className="block font-mono text-[9px] tracking-[0.18em] uppercase text-nex-muted">Pays</span>
          <span data-testid={`fin-inv-paydate-${inv.id}`} className="font-mono text-xs text-nex-gold">{inv.pay_date}</span>
        </span>
        <span className="w-28 text-right">
          <span className="block font-mono text-sm text-nex-silver">{money(inv.total_amount)}</span>
          <span data-testid={`fin-inv-balance-${inv.id}`} className="font-mono text-[10px] text-nex-muted">{money(inv.balance_due)} due</span>
        </span>
      </div>
      <InvoiceActions inv={inv} onChanged={onChanged} />
    </li>
  );
}

export default function InvoicesView({ onOpen }) {
  const [adding, setAdding] = useState(false);
  const [state, load] = useLoad(() => finApi.get("/invoices"), []);
  return (
    <div className="flex flex-col flex-1 min-h-0">
      <div className="px-5 py-3 flex items-center gap-2 border-b border-white/5">
        {!adding && <button type="button" onClick={() => setAdding(true)} data-testid="fin-inv-new" className={`${btnGold} inline-flex items-center gap-1.5`}><Plus className="h-3 w-3" /> New invoice</button>}
        <span className="ml-auto font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Sorted by pay date</span>
        <button type="button" onClick={load} data-testid="fin-inv-refresh" aria-label="Refresh" className="p-1.5 text-nex-muted hover:text-nex-gold"><RotateCw className="h-3.5 w-3.5" /></button>
      </div>
      {adding && <div className="px-5 pt-3"><InvoiceForm onCancel={() => setAdding(false)} onDone={(id) => { setAdding(false); onOpen(id); }} /></div>}
      {state.loading && !state.data ? <Loading testid="fin-inv-loading" label="Loading invoices…" />
        : state.error ? <ErrorBox testid="fin-inv-error" error={state.error} onRetry={load} />
        : state.data.invoices.length ? (
          <ul data-testid="fin-inv-list" className="flex-1 overflow-y-auto divide-y divide-white/5">
            {state.data.invoices.map((inv) => <InvoiceRow key={inv.id} inv={inv} onOpen={onOpen} onChanged={load} />)}
          </ul>
        ) : <Empty testid="fin-inv-empty">No invoices yet.</Empty>}
    </div>
  );
}
