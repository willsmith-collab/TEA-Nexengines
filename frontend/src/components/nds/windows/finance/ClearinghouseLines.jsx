import React, { useState } from "react";
import { Link2, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";

const blank = () => ({ source: "", expected_amount: "", received_amount: "", ref_type: null, ref_id: null, notes: "" });
const num = (v) => Number(v) || 0;
export const varianceClass = (v) => (Math.abs(v) > 0 ? "text-red-300" : "text-emerald-300");

function Candidates({ rec, onPick, onClose }) {
  const [list, setList] = useState(null);
  React.useEffect(() => { finApi.get(`/clearinghouse/${rec.id}/candidates`).then((d) => setList(d.candidates)).catch((e) => toast.error(finErr(e))); }, [rec.id]);
  return (
    <div data-testid="fin-ch-candidates" className="border border-nex-gold/30 rounded-sm p-3 space-y-2 bg-white/[0.02]">
      <div className="flex items-center"><span className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Processed agency distributions in period</span>
        <button type="button" onClick={onClose} data-testid="fin-ch-candidates-close" className="ml-auto font-mono text-[10px] uppercase text-nex-muted">Close</button></div>
      {!list ? <div className="text-xs text-nex-muted">Loading…</div> : !list.length ? <div data-testid="fin-ch-candidates-empty" className="text-xs text-nex-muted">Nothing unlinked in this period.</div> : list.map((x) => (
        <button key={x.id} type="button" onClick={() => onPick(x)} data-testid={`fin-ch-candidate-${x.id}`} className="w-full flex items-center gap-3 px-2 py-1.5 text-left text-sm hover:bg-nex-gold/5 rounded-sm">
          <span className="text-nex-silver">{x.agency_name}</span><span className="font-mono text-[10px] text-nex-muted">{x.distribution_date} · {x.direction}</span>
          <span className="text-xs text-nex-muted truncate">{x.purpose}</span><span className="ml-auto font-mono text-nex-gold">{money(x.amount)}</span>
        </button>
      ))}
    </div>
  );
}

/** Clearinghouse line items: editable while open/flagged (SA); ref lines derive received from the ledger. */
export default function ClearinghouseLines({ rec, reload }) {
  const isSuper = useIsSuper();
  const editable = isSuper && ["open", "flagged"].includes(rec.status);
  const [rows, setRows] = useState(() => rec.line_items.map((li) => ({ ...li, expected_amount: String(li.expected_amount), received_amount: String(li.received_amount) })));
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const set = (i, k) => (e) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: e.target.value } : r)));
  const pick = (x) => { setRows((rs) => [...rs, { ...blank(), source: x.agency_name, expected_amount: String(x.amount), ref_type: "agency_distribution", ref_id: x.id, notes: x.ref_number || "" }]); setPicking(false); };
  const save = async () => {
    setBusy(true);
    try {
      await finApi.patch(`/clearinghouse/${rec.id}`, { line_items: rows.map((r) => ({ source: r.source, expected_amount: num(r.expected_amount), received_amount: r.ref_id ? 0 : num(r.received_amount), ref_type: r.ref_type, ref_id: r.ref_id, notes: r.notes || "" })) });
      toast.success("Line items saved");
      reload();
    } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const exp = rows.reduce((a, r) => a + num(r.expected_amount), 0);
  return (
    <div data-testid="fin-ch-lines" className="space-y-2">
      <span className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Line items {editable ? "· editable" : "· read-only"}</span>
      <div className="border border-white/10 rounded-sm overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead><tr className="font-mono text-[9px] tracking-[0.16em] uppercase text-nex-muted">{["Source", "Expected", "Received", "Ref", "Notes", ""].map((h) => <th key={h} className="px-2 py-2 font-normal">{h}</th>)}</tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} data-testid={`fin-ch-line-${i}`} className="border-t border-white/5">
                <td className="px-2 py-1.5">{editable ? <input value={r.source} onChange={set(i, "source")} data-testid={`fin-ch-line-${i}-source`} className={`${field} !py-1 w-36`} /> : <span className="text-nex-silver">{r.source}</span>}</td>
                <td className="px-2 py-1.5">{editable ? <input type="number" min="0" step="0.01" value={r.expected_amount} onChange={set(i, "expected_amount")} data-testid={`fin-ch-line-${i}-expected`} className={`${field} !py-1 w-24`} /> : <span className="font-mono text-xs text-nex-silver">{money(r.expected_amount)}</span>}</td>
                <td className="px-2 py-1.5">{r.ref_id ? <span data-testid={`fin-ch-line-${i}-received`} className="font-mono text-xs text-nex-silver">{r.derived ? money(r.received_amount) : "auto on save"} <span className="text-nex-muted">· ledger</span></span>
                  : editable ? <input type="number" min="0" step="0.01" value={r.received_amount} onChange={set(i, "received_amount")} data-testid={`fin-ch-line-${i}-received`} className={`${field} !py-1 w-24`} /> : <span className="font-mono text-xs text-nex-silver">{money(r.received_amount)}</span>}</td>
                <td className="px-2 py-1.5 font-mono text-[10px] text-nex-muted">{r.ref_id ? <span className="inline-flex items-center gap-1"><Link2 className="h-3 w-3" />{r.ref_type} · {r.ref_id.slice(0, 8)}</span> : "manual"}</td>
                <td className="px-2 py-1.5">{editable ? <input value={r.notes || ""} onChange={set(i, "notes")} data-testid={`fin-ch-line-${i}-notes`} className={`${field} !py-1 w-32`} /> : <span className="text-xs text-nex-muted">{r.notes}</span>}</td>
                <td className="px-2 py-1.5">{editable && <button type="button" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))} data-testid={`fin-ch-line-${i}-remove`} aria-label="Remove line" className="text-nex-muted hover:text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>}</td>
              </tr>
            ))}
            <tr className="border-t border-nex-gold/30 font-mono text-xs">
              <td className="px-2 py-2 text-right text-nex-muted uppercase tracking-[0.2em] text-[10px]">Totals</td>
              <td data-testid="fin-ch-total-expected" className="px-2 py-2 text-nex-silver">{money(editable ? exp : rec.total_expected)}</td>
              <td data-testid="fin-ch-total-received" className="px-2 py-2 text-nex-silver">{money(rec.total_received)}</td>
              <td colSpan={3} data-testid="fin-ch-total-variance" className={`px-2 py-2 ${varianceClass(rec.total_variance)}`}>Variance {money(rec.total_variance)} {editable && "(saved)"}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {picking && <Candidates rec={rec} onPick={pick} onClose={() => setPicking(false)} />}
      {editable && (
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setRows((rs) => [...rs, blank()])} data-testid="fin-ch-add-line" className={`${btnGold} inline-flex items-center gap-1`}><Plus className="h-3 w-3" /> Add line</button>
          <button type="button" onClick={() => setPicking(true)} data-testid="fin-ch-add-from-ledger" className={`${btnGold} inline-flex items-center gap-1`}><Link2 className="h-3 w-3" /> Add from ledger</button>
          <button type="button" disabled={busy || rows.some((r) => !r.source.trim())} onClick={save} data-testid="fin-ch-save" className={`${btnGold} ml-auto`}>Save lines</button>
        </div>
      )}
    </div>
  );
}
