import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { BUCKET_LABEL, finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnRed, field } from "@/components/nds/windows/finance/parts";

const blank = { bucket: "savings", direction: "debit", amount: "", original_txn_id: "" };

export function PaycheckCorrection({ pc, onDone, onCancel }) {
  const [ledger, setLedger] = useState(null);
  const [entries, setEntries] = useState([{ ...blank }]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { finApi.get(`/paychecks/${pc.id}/ledger`).then(setLedger).catch((e) => toast.error(finErr(e))); }, [pc.id]);
  const set = (i, k) => (e) => setEntries((xs) => xs.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)));
  const reverse = (t) => setEntries((xs) => [...xs.filter((x) => x.amount), {
    bucket: t.bucket, direction: t.direction === "debit" ? "credit" : "debit", amount: String(t.amount), original_txn_id: t.id }]);
  const ok = reason.trim() && entries.every((x) => Number(x.amount) > 0);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await finApi.post(`/paychecks/${pc.id}/corrections`, { reason, entries: entries.map((x) => ({ ...x, amount: Number(x.amount), original_txn_id: x.original_txn_id || null })) });
      toast.success("Ledger correction posted");
      onDone();
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  const id = pc.id;
  return (
    <form onSubmit={submit} data-testid={`fin-paycheck-correction-form-${id}`} className="p-3 border border-red-400/30 rounded-sm space-y-2 bg-red-400/[0.03]">
      <div className="nds-label-dim text-[10px]">Ledger rows from this paycheck · tap one to fill a reversing entry</div>
      {!ledger ? <div className="text-[11px] text-nex-muted">Loading…</div> : ledger.rows.length ? ledger.rows.map((t) => (
        <button type="button" key={t.id} onClick={() => reverse(t)} data-testid={`fin-paycheck-ledger-row-${t.id}`}
          className="w-full text-left text-[11px] text-nex-silver hover:bg-white/[0.04] px-2 py-1 border border-white/5">
          {new Date(t.created_at).toLocaleDateString()} · {BUCKET_LABEL[t.bucket] || t.bucket} · {t.direction === "debit" ? "−" : "+"}{money(t.amount)} · {t.type}{t.voided ? " · voided" : ""} · {t.description || t.reason || ""}
        </button>
      )) : <div className="text-[11px] text-nex-muted">No linked ledger rows found.</div>}
      {entries.map((x, i) => (
        <div key={i} className="grid grid-cols-4 gap-2">
          <select value={x.bucket} onChange={set(i, "bucket")} data-testid={`fin-correction-bucket-${i}-${id}`} className={field}>
            {(ledger?.buckets || ["savings"]).map((b) => <option key={b} value={b}>{BUCKET_LABEL[b] || b}</option>)}
          </select>
          <select value={x.direction} onChange={set(i, "direction")} data-testid={`fin-correction-direction-${i}-${id}`} className={field}>
            <option value="debit">debit (−)</option><option value="credit">credit (+)</option>
          </select>
          <input type="number" min="0.01" step="0.01" value={x.amount} onChange={set(i, "amount")} placeholder="Amount" data-testid={`fin-correction-amount-${i}-${id}`} className={field} />
          <button type="button" onClick={() => setEntries((xs) => xs.filter((_, j) => j !== i))} disabled={entries.length === 1} data-testid={`fin-correction-remove-${i}-${id}`} className="font-mono text-[10px] uppercase text-nex-muted">Remove</button>
        </div>
      ))}
      <button type="button" onClick={() => setEntries((xs) => [...xs, { ...blank }])} data-testid={`fin-correction-add-${id}`} className="font-mono text-[10px] uppercase text-nex-gold">+ Add entry</button>
      <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (required)" data-testid={`fin-correction-reason-${id}`} className={`${field} w-full`} />
      <div className="flex items-center gap-2">
        <span className="text-[11px] text-nex-muted">Super admin only · posts correction rows to the ledger · recorded in the money trail</span>
        <button type="button" onClick={onCancel} data-testid={`fin-correction-cancel-${id}`} className="ml-auto font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
        <button type="submit" disabled={busy || !ok} data-testid={`fin-correction-submit-${id}`} className={btnRed}>Post correction</button>
      </div>
    </form>
  );
}

export const CorrectionButton = ({ pc, onClick }) => (
  <button type="button" onClick={onClick} data-testid={`fin-paycheck-correction-${pc.id}`} className={btnGold}>Ledger correction</button>
);
