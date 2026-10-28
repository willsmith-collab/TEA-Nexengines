import React, { useEffect, useState } from "react";
import { Undo2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { btnGold, btnRed } from "@/components/nds/windows/finance/parts";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { UndoPreview } from "@/components/nds/windows/finance/flow/UndoPreview";

/** Super admin: undo an early self-logged paycheck on this week and re-link the week to its unpaid employer invoice. */
export function UndoSelfLog({ rid, w, onDone, autoPaycheck }) {
  const sa = useIsSuper();
  const pcs = w.paychecks_went || [];
  const [open, setOpen] = useState(false);
  const [pid, setPid] = useState(null);
  const [moves, setMoves] = useState(null);
  const [fixes, setFixes] = useState(null);
  const [shortfall, setShortfall] = useState(null);
  const [p, setP] = useState(null);
  const [err, setErr] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const body = (extra = {}) => ({ week: w.week_ending, paycheck_id: pid, include_moves: moves, include_fixes: fixes, shortfall, note, ...extra });
  useEffect(() => { if (autoPaycheck && pcs.some((x) => x.paycheck_id === autoPaycheck)) { setPid(autoPaycheck); setOpen(true); } }, [autoPaycheck]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open || !pid) return;
    setErr(null);
    finApi.post(`/flow/dues/${rid}/undo-selflog/preview`, body()).then(setP).catch((e) => { setP(null); setErr(finErr(e)); });
  }, [open, pid, JSON.stringify(moves), JSON.stringify(fixes), shortfall]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!sa || !w.due || !pcs.length) return null;
  const start = () => { setPid(pcs.length === 1 ? pcs[0].paycheck_id : null); setMoves(null); setFixes(null); setShortfall(null); setP(null); setErr(null); setNote(""); setOpen(true); };
  const toggleFix = (id) => setFixes((p?.reverts || []).filter((f) => (f.fix_id === id ? !f.included : f.included)).map((f) => f.fix_id));
  const toggle = (id) => setMoves((p?.moves || []).filter((m) => (m.fix_id === id ? !m.included : m.included)).map((m) => m.fix_id));
  const confirm = async () => {
    setBusy(true);
    try { const r = await finApi.post(`/flow/dues/${rid}/undo-selflog`, body()); toast.success(`Self-log undone · ${r.posted} counter-entr${r.posted === 1 ? "y" : "ies"} posted`); setOpen(false); onDone?.(); }
    catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  const short = p && Object.keys(p.shortfall || {}).length > 0;
  return (
    <>
      <button type="button" onClick={start} data-testid={`flow-duesr-undo-${w.week_ending}`} className="inline-flex items-center gap-1 text-[11px] text-nex-muted hover:text-nex-gold"><Undo2 className="h-3 w-3" />Undo early self-log</button>
      <Dialog open={open} onOpenChange={(v) => !v && setOpen(false)}>
        <DialogContent className="bg-[#0b0f1f] border-white/10 text-nex-silver max-w-2xl max-h-[90vh] overflow-y-auto" data-testid="undo-dialog">
          <DialogHeader><DialogTitle className="font-serif text-nex-silver">Undo early self-log · week ending {w.week_ending}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            {pcs.length > 1 && <div className="flex flex-wrap gap-2" data-testid="undo-pick">{pcs.map((x) => (
              <button key={x.paycheck_id} type="button" onClick={() => { setPid(x.paycheck_id); setMoves(null); setFixes(null); }} aria-pressed={pid === x.paycheck_id} data-testid={`undo-pick-${x.paycheck_id.slice(0, 8)}`}
                className={`px-2.5 py-1 rounded-sm border text-[11px] font-mono ${pid === x.paycheck_id ? "border-nex-gold text-nex-gold" : "border-white/10 text-nex-muted"}`}>{x.employer} · {money(x.gross)}</button>))}</div>}
            {!pid && <div className="text-xs text-nex-muted">Pick the paycheck to undo. Only that one is voided.</div>}
            {err && <div className="p-2 rounded-sm border border-amber-400/40 bg-amber-500/[0.06] text-xs text-amber-200" data-testid="undo-stop">{err}</div>}
            {p && <UndoPreview p={p} onToggleMove={toggle} onToggleFix={toggleFix} />}
            {short && <div className="p-2 rounded-sm border border-red-400/40 bg-red-500/[0.06] text-xs space-y-1.5" data-testid="undo-shortfall">
              <div className="text-red-200">The cash was already spent: reversing puts {Object.entries(p.shortfall).map(([b, a]) => `${b === "checking" ? "Cash in Hand" : "Savings"} ${money(a)} below $0`).join(" and ")}.</div>
              {!p.left_program && <button type="button" onClick={() => setShortfall("loc")} aria-pressed={shortfall === "loc"} data-testid="undo-shortfall-loc" className={btnGold}>Leave it on Line of Credit</button>}
              <button type="button" onClick={() => setOpen(false)} data-testid="undo-shortfall-cancel" className={`${btnRed} ml-2`}>Cancel</button></div>}
            {p && <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason (required) — e.g. employer invoice not paid yet; pay was self-logged early" data-testid="undo-note"
              className="w-full min-h-[60px] bg-black/30 border border-white/10 rounded-sm p-2 text-xs" />}
            {p && <div className="flex justify-end gap-2"><button type="button" onClick={() => setOpen(false)} data-testid="undo-cancel" className={btnRed}>Cancel</button>
              <button type="button" disabled={busy || p.needs_choice || note.replace(/[^A-Za-z]/g, "").length < 5} onClick={confirm} data-testid="undo-confirm" className={btnGold}>{busy ? "Posting…" : "Confirm · post counter-entries"}</button></div>}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
