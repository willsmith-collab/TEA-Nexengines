import React, { useEffect, useState } from "react";
import { Ban, MoveRight, Pencil } from "lucide-react";
import { toast } from "sonner";
import { BUCKET_LABEL, finApi, finErr } from "@/lib/financeApi";
import { btnGold, btnRed, field } from "@/components/nds/windows/finance/parts";

const MODES = [["void", "Void it", Ban], ["fix", "Fix amount or category", Pencil], ["move", "Move to the right resident", MoveRight]];
const HINT = {
  void: "Posts an equal reversing entry. The original stays in history marked void.",
  fix: "Reverses the original and posts a corrected entry so the totals are right.",
  move: "Reverses it on this resident and posts the same entry on the right resident.",
};

/** Super-admin fixes for one ledger row. Every fix needs a reason and is logged. */
export function FixPanel({ d, onDone }) {
  const t = d.transaction;
  const [mode, setMode] = useState(null);
  const [reason, setReason] = useState("");
  const [amount, setAmount] = useState(String(t.amount));
  const [type, setType] = useState(t.type);
  const [bucket, setBucket] = useState(t.bucket);
  const [rid, setRid] = useState("");
  const [residents, setResidents] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (mode === "move" && !residents.length) finApi.get("/residents", { status: "all" }).then((x) => setResidents(x.residents)).catch(() => {}); }, [mode, residents.length]);
  if (!d.can_fix) return <p data-testid="flow-fix-locked" className="text-xs text-nex-muted">{t.voided ? "This row is already voided." : t.void_of ? "This is a reversal entry. Open the original under Linked entries to fix it." : "This row is an automatic mirror or archive move, so it can't be fixed here. Fix the row it came from instead."}</p>;
  const go = async () => {
    setBusy(true);
    try {
      const body = mode === "void" ? { reason } : mode === "fix" ? { reason, amount: Number(amount), type, bucket } : { reason, resident_id: rid };
      await finApi.post(`/flow/txn/${t.id}/${mode}`, body);
      toast.success({ void: "Voided", fix: "Fixed · corrected entry posted", move: "Moved to the right resident" }[mode]);
      onDone();
    } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const ready = reason.trim().length >= 3 && (mode !== "move" || rid) && (mode !== "fix" || Number(amount) > 0);
  return (
    <div data-testid="flow-fix" className="space-y-3">
      <div className="flex flex-wrap gap-2">{MODES.map(([k, l, Icon]) => (
        <button key={k} type="button" onClick={() => setMode(mode === k ? null : k)} data-testid={`flow-fix-${k}`} className={`${k === "void" ? btnRed : btnGold} inline-flex items-center gap-1.5 ${mode === k ? "bg-white/10" : ""}`}><Icon className="h-3 w-3" />{l}</button>))}</div>
      {mode && (
        <div className="p-4 border border-nex-gold/30 rounded-sm space-y-3" data-testid={`flow-fix-form-${mode}`}>
          <p className="text-xs text-nex-muted">{HINT[mode]}</p>
          {mode === "fix" && (
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Correct amount</span><input type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} data-testid="flow-fix-amount" className={`${field} w-full`} /></label>
              <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Type</span><select value={type} onChange={(e) => setType(e.target.value)} data-testid="flow-fix-type" className={`${field} w-full`}>
                {Object.entries(d.types).filter(([k]) => !k.startsWith("archive_") && k !== "correction").map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
              <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Bucket</span><select value={bucket} onChange={(e) => setBucket(e.target.value)} data-testid="flow-fix-bucket" className={`${field} w-full`}>
                {d.buckets.map((b) => <option key={b} value={b}>{BUCKET_LABEL[b] || b}</option>)}</select></label>
            </div>)}
          {mode === "move" && (
            <label className="space-y-1 block"><span className="nds-label-dim text-[9px] block">Right resident</span><select value={rid} onChange={(e) => setRid(e.target.value)} data-testid="flow-move-resident" className={`${field} w-full`}>
              <option value="">Select…</option>{residents.filter((x) => x.id !== t.resident_id).map((x) => <option key={x.id} value={x.id}>{x.first_name} {x.last_name}{x.status === "archived" ? " (archived)" : ""}</option>)}</select></label>)}
          <label className="space-y-1 block"><span className="nds-label-dim text-[9px] block">Reason (required, saved in history)</span>
            <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="flow-fix-reason" className={`${field} w-full`} /></label>
          <button type="button" disabled={!ready || busy} onClick={go} data-testid="flow-fix-submit" className={mode === "void" ? btnRed : btnGold}>{busy ? "Working…" : "Confirm"}</button>
        </div>
      )}
    </div>
  );
}
