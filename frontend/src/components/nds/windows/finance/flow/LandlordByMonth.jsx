import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { PayLandlordButton } from "@/components/nds/windows/finance/flow/PayLandlord";

const label = (m) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en-US", { month: "short", year: "numeric" });

/** Rent escrow tab: what's owed to the landlord month by month, newest first, with a running total. */
export function LandlordByMonth({ reload, onPaid }) {
  const sa = useIsSuper();
  const [d, setD] = useState(null);
  useEffect(() => { if (sa) finApi.get("/landlord/pay/by-month").then(setD).catch(() => setD({ months: [] })); }, [sa, reload]);
  if (!sa) return null;
  if (!d) return <Loader2 className="h-4 w-4 animate-spin text-nex-muted" data-testid="ll-month-loading" />;
  const cur = d.months[0];
  return (
    <div className="border border-white/10 rounded-sm bg-black/30" data-testid="ll-month">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-4 py-3 border-b border-white/10">
        <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-gold">Owed to landlord by month</span>
        {cur && <span className="text-xs text-nex-silver" data-testid="ll-month-current">{label(cur.month)}: <b className="font-mono">{money(cur.owed)}</b> owed now{cur.rent_waiting > 0 && <> · <span className="text-amber-200">{money(cur.rent_waiting)} more once employers pay</span></>}</span>}
        {cur && cur.owed > 0 && <PayLandlordButton testid="ll-month-pay" label="Pay this month" onChanged={onPaid}
          prefill={{ amount: cur.owed.toFixed(2), covers_from: `${cur.month}-01`, covers_to: new Date(+cur.month.slice(0, 4), +cur.month.slice(5, 7), 0).toLocaleDateString("en-CA"), memo: `Rent received ${label(cur.month)}` }} />}
        <span className="ml-auto text-xs text-nex-muted" data-testid="ll-month-total">All months since {d.since}: <b className="font-mono text-nex-silver">{money(d.total_owed)}</b></span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs font-mono">
          <thead><tr className="text-[10px] uppercase tracking-[0.12em] text-nex-muted">
            {["Month", "Rent received", "Waiting on invoices", "Paid to landlord", "Reimbursed costs", "Owed this month", "Running total"].map((h) => <th key={h} className="text-right first:text-left px-3 py-2 font-normal whitespace-nowrap">{h}</th>)}
          </tr></thead>
          <tbody>
            {d.months.map((x, i) => (
              <tr key={x.month} className={`border-t border-white/5 ${i === 0 ? "bg-nex-gold/5" : ""}`} data-testid={`ll-month-row-${x.month}`}>
                <td className="whitespace-nowrap px-3 py-2 text-left text-nex-silver">{label(x.month)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">{money(x.rent_collected)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right text-amber-200">{x.rent_waiting ? money(x.rent_waiting) : "—"}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">{x.landlord_paid ? `−${money(x.landlord_paid)}` : "—"}{x.checks ? <span className="text-nex-muted"> · {x.checks}</span> : null}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">{x.deducted ? `−${money(x.deducted)}` : "—"}</td>
                <td className={`whitespace-nowrap px-3 py-2 text-right ${x.owed < 0 ? "text-sky-300" : "text-nex-gold"}`} data-testid={`ll-month-owed-${x.month}`}>{money(x.owed)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right text-nex-silver">{money(x.running)}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
      <p className="px-4 py-2 text-[10px] text-nex-muted border-t border-white/5">Rent counts in the month the money arrived: the day the employer paid the invoice, or the pay date of a logged self-pay paycheck. Waiting on invoices isn't owed until the employer pays. A negative month means checks that month also covered earlier months. Months before Nov 2026 come from old-portal figures.</p>
    </div>
  );
}
