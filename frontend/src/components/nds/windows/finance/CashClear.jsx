import React, { useState } from "react";
import { CheckCircle2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { when } from "@/components/nds/windows/finance/parts";

const NOTE = "Paid out of the old portal";

/** Approved paycheck whose Cash in Hand isn't accounted for yet (not on the register, not reconciled elsewhere). */
export const needsCash = (pc) => pc.status === "verified" && (pc.no_cash || !pc.cash_registered) && !pc.archived && !pc.cash_cleared && !pc.received_at;

const clear = async (ids, onDone) => {
  try {
    const d = await finApi.post("/paychecks/clear-cash", { ids, note: NOTE });
    toast.success(`${d.cleared.length} reconciled · Petty Cash not touched${d.skipped.length ? ` · ${d.skipped.length} skipped` : ""}`);
    onDone?.();
  } catch (e) { toast.error(finErr(e)); }
};

const r2 = (v) => Math.round(v * 100) / 100;
const METHODS = [["check", "Check"], ["digital", "Zelle / Cash App"], ["cash", "Cash"], ["old", "Old portal"]];

/** What each way of paying does to the bank and Petty Cash for this paycheck. */
const effect = (m, g, n, due) => ({
  check: [`Bank +${money(g)} (check face value)`, n ? `Give resident ${money(n)} from Petty Cash` : "Petty Cash: no change"],
  digital: [`Bank +${money(due)} (amount due)`, "Petty Cash: no change", `${money(g)} saved as reported income only`],
  cash: [`Petty Cash +${money(r2(g - n))}`, n ? `${money(n)} stays with the resident as Cash in Hand` : null],
  old: ["Nothing moves · already paid out of the old portal"],
}[m].filter(Boolean));

/** Green pill next to Hand Out Cash: how the resident paid (check / Zelle / cash) or "old portal" (nothing moves). */
export function ReconciledPill({ pc, onDone }) {
  const [open, setOpen] = useState(false);
  const [m, setM] = useState(pc.invoice_backed ? "old" : "check");
  const [busy, setBusy] = useState(false);
  const g = pc.gross_amount || 0;
  const n = r2((pc.split?.checking || 0) + (pc.split?.tithe || 0));
  const due = r2(g - n);
  const go = async () => {
    setBusy(true);
    if (m === "old") await clear([pc.id], onDone);
    else {
      try { await finApi.post(`/paychecks/${pc.id}/receive`, { method: m }); toast.success(m === "check" && n ? `Recorded · give ${money(n)} from Petty Cash` : "Reconciled · money recorded"); onDone?.(); }
      catch (e) { toast.error(finErr(e)); }
    }
    setBusy(false); setOpen(false);
  };
  const pill = "inline-flex items-center gap-1 px-2.5 py-1 rounded-full border border-emerald-400/60 bg-emerald-500/10 text-emerald-300 font-mono text-[9px] tracking-[0.18em] uppercase hover:bg-emerald-500/25 transition-colors";
  if (!open) return <button type="button" onClick={() => setOpen(true)} data-testid={`fin-paycheck-reconcile-${pc.id}`} className={pill}><CheckCircle2 className="h-3 w-3" /> Reconciled</button>;
  return (
    <div data-testid={`fin-paycheck-reconcile-panel-${pc.id}`} className="basis-full mt-1 p-3 border border-emerald-400/30 bg-emerald-500/5 rounded-sm space-y-2 text-[11px]">
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-nex-silver">
        <span>Paycheck {money(g)}</span><span>Amount due {money(due)}</span><span>Cash in Hand {money(n)}</span>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {METHODS.filter(([k]) => !pc.invoice_backed || k === "old").map(([k, label]) => (
          <button key={k} type="button" onClick={() => setM(k)} data-testid={`fin-paycheck-reconcile-method-${k}-${pc.id}`}
            className={`px-2.5 py-1 rounded-full border font-mono text-[10px] uppercase tracking-[0.12em] ${m === k ? "border-emerald-400 text-emerald-200 bg-emerald-500/20" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>{label}</button>))}
      </div>
      {pc.invoice_backed && <p className="text-nex-muted">Invoice-backed: the bank goes up when the employer's invoice is marked paid. Use Hand Out Cash, or Old portal if the cash was already paid.</p>}
      <ul data-testid={`fin-paycheck-reconcile-effect-${pc.id}`} className="space-y-0.5">
        {effect(m, g, n, due).map((t) => <li key={t} className={t.startsWith("Give resident") ? "text-amber-200 font-medium" : "text-emerald-200"}>{t}</li>)}
      </ul>
      {!pc.invoice_backed && m !== "old" && <p className="text-nex-muted">Different amount than {money(g)}? Fix the paycheck with a Ledger Correction first so the 35% rule re-splits it.</p>}
      <div className="flex gap-2">
        <button type="button" disabled={busy} onClick={go} data-testid={`fin-paycheck-reconcile-confirm-${pc.id}`} className={pill}>{busy ? "Saving…" : "Confirm"}</button>
        <button type="button" onClick={() => setOpen(false)} data-testid={`fin-paycheck-reconcile-cancel-${pc.id}`} className="font-mono text-[10px] uppercase text-nex-muted hover:text-nex-silver">Cancel</button>
      </div>
    </div>
  );
}

const HOW = { check: "Check deposited", digital: "Zelle / Cash App", cash: "Cash received" };
export const ReceivedNote = ({ pc }) => (
  <div data-testid={`fin-paycheck-received-${pc.id}`} className="inline-flex items-center gap-1.5 text-[11px] text-emerald-300">
    <CheckCircle2 className="h-3.5 w-3.5" /> Reconciled · {HOW[pc.received.method]} · {pc.received.method === "digital" ? `bank +${money(pc.received.due)} · ${money(pc.received.reported_total)} reported income` : pc.received.method === "check" ? `bank +${money(pc.received.check)}` : `Petty Cash +${money(pc.received.due)}`} · {pc.received_by?.name || "—"} · {when(pc.received_at)}
  </div>
);

export const ReconciledNote = ({ pc }) => (
  <div data-testid={`fin-paycheck-reconciled-${pc.id}`} className="inline-flex items-center gap-1.5 text-[11px] text-emerald-300">
    <CheckCircle2 className="h-3.5 w-3.5" /> Reconciled · {pc.cash_cleared.note} · {pc.cash_cleared.by?.name || "—"} · {when(pc.cash_cleared.at)} · Petty Cash not touched
  </div>
);

/** Bulk: reconcile every checked paycheck at once. */
export function CashClearBar({ ids, onDone, testid = "fin-cash-clear-bar" }) {
  const [busy, setBusy] = useState(false);
  if (!ids.length) return null;
  return (
    <div data-testid={testid} className="flex flex-wrap items-center gap-3 px-3 py-2 border border-emerald-400/40 bg-emerald-500/5 rounded-sm">
      <span className="text-[11px] text-emerald-200">{ids.length} checked · already paid outside the new Petty Cash</span>
      <button type="button" disabled={busy} data-testid={`${testid}-go`}
        onClick={async () => { if (!window.confirm(`Mark ${ids.length} paycheck${ids.length === 1 ? "" : "s"} reconciled (${NOTE})? Petty Cash won't change.`)) return; setBusy(true); await clear(ids, onDone); setBusy(false); }}
        className="inline-flex items-center gap-1 px-3 py-1 rounded-full border border-emerald-400/60 bg-emerald-500/15 text-emerald-200 font-mono text-[10px] tracking-[0.18em] uppercase hover:bg-emerald-500/30">
        <CheckCircle2 className="h-3 w-3" /> Mark all checked reconciled
      </button>
    </div>
  );
}
