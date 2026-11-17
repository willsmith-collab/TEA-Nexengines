import React, { useEffect, useState } from "react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

/** Read-only look at the invoice a paycheck came from. */
export function InvoicePreview({ id, open, onOpenChange }) {
  const [inv, setInv] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => { if (open && id) { setErr(""); finApi.get(`/invoices/${id}`).then(setInv).catch((e) => setErr(finErr(e))); } }, [open, id]);
  const lines = inv?.lines || [];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="bg-[#0b1220] border-white/15 text-white max-w-2xl" data-testid="invoice-preview-dialog">
        <DialogHeader><DialogTitle>Invoice {inv ? `#${inv.invoice_number}` : ""}</DialogTitle></DialogHeader>
        {err ? <div className="text-sm text-red-300" data-testid="invoice-preview-error">{err}</div> : !inv ? <div className="text-sm text-white/50" data-testid="invoice-preview-loading">Loading invoice…</div> : (
          <div className="space-y-3 text-sm" data-testid="invoice-preview-body">
            <div className="grid grid-cols-2 gap-2 font-mono text-[11px] text-white/70">
              <span data-testid="invoice-preview-vendor">Vendor · {inv.vendor_name}</span>
              <span data-testid="invoice-preview-status">Status · {inv.status}</span>
              <span>Work · {inv.period_start} → {inv.period_end}</span>
              <span>Pay date · {inv.pay_date || "—"}</span>
              <span>Invoice date · {inv.invoice_date}</span>
              {inv.due_date && <span>Due · {inv.due_date}</span>}
            </div>
            <ul className="divide-y divide-white/10 border border-white/10 rounded-sm" data-testid="invoice-preview-lines">
              {lines.map((l) => (
                <li key={l.id} className="p-2 flex flex-wrap gap-x-4 gap-y-1 items-center" data-testid={`invoice-preview-line-${l.id}`}>
                  <span className="flex-1 min-w-[180px]">{l.description}</span>
                  <span className="font-mono text-[11px] text-nex-gold">Bill {money(l.line_bill ?? l.line_total)}</span>
                  {l.line_pay != null && <span className="font-mono text-[11px] text-sky-200">Resident pay {money(l.line_pay)}</span>}
                  {l.agency_overhead != null && <span className="font-mono text-[11px] text-emerald-300">Agency {money(l.agency_overhead)}</span>}
                </li>))}
              {!lines.length && <li className="p-2 text-white/50">No lines</li>}
            </ul>
            <div className="flex flex-wrap gap-4 font-mono text-xs">
              <span className="text-nex-gold" data-testid="invoice-preview-total">Total {money(inv.total_amount)}</span>
              <span className="text-white/70">Paid {money(inv.paid_amount || 0)}</span>
              <span className="text-white/70" data-testid="invoice-preview-balance">Balance {money(inv.balance_due)}</span>
            </div>
            <p className="text-[11px] text-white/40">Read-only preview</p>
          </div>)}
      </DialogContent>
    </Dialog>
  );
}
