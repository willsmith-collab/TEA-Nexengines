import React, { useState } from "react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";

/** A money line with no resident: make it one resident's pay so their paycheck is created from this invoice. */
function AssignLine({ iid, row, people, onDone }) {
  const [rid, setRid] = useState(people.length === 1 ? people[0].resident_id : "");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    const who = people.find((p) => p.resident_id === rid)?.name;
    if (!window.confirm(`Make this ${money(row.total)} line ${who}'s pay? Their paycheck is created and linked from this invoice.`)) return;
    setBusy(true);
    try { const r = await finApi.post(`/invoices/${iid}/lines/${row.line_id}/assign`, { resident_id: rid }); toast.success(`${r.resident} · ${money(r.pay)} pay · paycheck ${r.created ? "created" : r.linked ? "linked" : "queued for review"}`); onDone?.(); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <span className="ml-2 inline-flex items-center gap-1" data-testid={`fin-inv-assign-${row.line_id}`}>
      <select value={rid} onChange={(e) => setRid(e.target.value)} data-testid={`fin-inv-assign-pick-${row.line_id}`} className="bg-black/40 border border-white/10 rounded-sm px-1 py-0.5 text-[11px]">
        <option value="">Assign to resident…</option>{people.map((p) => <option key={p.resident_id} value={p.resident_id}>{p.name}</option>)}
      </select>
      {rid && <button type="button" disabled={busy} onClick={go} data-testid={`fin-inv-assign-save-${row.line_id}`} className="text-nex-gold text-[11px] hover:underline">{busy ? "…" : "Assign"}</button>}
    </span>
  );
}

const hrs = (r) => (r.reg_hours == null ? "—" : `${+r.reg_hours.toFixed(2)}${r.ot_hours ? ` + ${+r.ot_hours.toFixed(2)} OT` : ""}`);

/** Per-resident hours, bill rate per hour and line total (same figures as the invoice PDF). */
export function ResidentBreakdown({ rows = [], iid, canAssign, onDone }) {
  if (!rows.length) return null;
  const hasHours = rows.some((r) => r.reg_hours != null);
  const reg = rows.reduce((a, r) => a + (r.reg_hours || 0), 0);
  const ot = rows.reduce((a, r) => a + (r.ot_hours || 0), 0);
  const people = rows.filter((r) => r.resident_id && !r.line_id);
  return (
    <div data-testid="fin-inv-breakdown" className="border border-white/10 rounded-sm overflow-x-auto">
      <table className="w-full text-xs min-w-[340px]">
        <thead className="whitespace-nowrap text-[10px] uppercase tracking-wider text-nex-muted bg-white/[0.03]">
          <tr><th className="text-left px-2 sm:px-3 py-2">Resident</th><th className="text-right px-2 sm:px-3 py-2">Hours</th>
            <th className="text-right px-2 sm:px-3 py-2">Cost/hr</th><th className="text-right px-2 sm:px-3 py-2">Total</th></tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.resident_id}-${i}`} data-testid={`fin-inv-breakdown-row-${i}`} className="border-t border-white/5">
              <td className="px-2 sm:px-3 py-1.5 text-nex-silver">{r.name}{r.item && <span className="text-nex-muted"> · {r.item}</span>}
                {canAssign && r.line_id && !r.resident_id && r.total > 0 && people.length > 0 && <AssignLine iid={iid} row={r} people={people} onDone={onDone} />}
                {!r.line_id && r.resident_id && <span className="text-amber-300/80 text-[10px] ml-2" data-testid={`fin-inv-no-pay-${r.resident_id}`}>no pay line</span>}</td>
              <td className="whitespace-nowrap px-2 sm:px-3 py-1.5 text-right font-mono" data-testid={`fin-inv-breakdown-hours-${i}`}>{hrs(r)}</td>
              <td className="whitespace-nowrap px-2 sm:px-3 py-1.5 text-right font-mono" data-testid={`fin-inv-breakdown-rate-${i}`}>{r.rate == null ? "—" : `${money(r.rate)}`}</td>
              <td className="px-2 sm:px-3 py-1.5 text-right font-mono text-white" data-testid={`fin-inv-breakdown-total-${i}`}>{r.total == null ? "—" : money(r.total)}</td>
            </tr>
          ))}
          {hasHours && (
            <tr className="border-t border-nex-gold/40 font-semibold" data-testid="fin-inv-breakdown-sum">
              <td className="px-2 sm:px-3 py-1.5">Total hours</td>
              <td className="whitespace-nowrap px-2 sm:px-3 py-1.5 text-right font-mono">{+reg.toFixed(2)}{ot ? ` + ${+ot.toFixed(2)} OT` : ""}</td>
              <td />
              <td className="px-2 sm:px-3 py-1.5 text-right font-mono text-white">{money(rows.reduce((a, r) => a + (r.total || 0), 0))}</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
