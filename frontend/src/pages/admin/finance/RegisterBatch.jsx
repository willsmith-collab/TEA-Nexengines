import React, { useState } from "react";
import { ChevronDown, ChevronRight, Layers, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import { fmtUsd } from "./FinanceLayout";

/** One line for a reimbursement check: total + memo + check #, expandable to the bills it covers. */
export const BatchLine = ({ b, rows, open, toggle, onClear, onUndo, children }) => {
  const cleared = rows.length > 0 && rows.every((x) => x.cleared);
  const dep = b.kind === "deposit";
  return (
    <div data-testid={`register-batch-${b.id}`} className="border-b border-nex-border/30 bg-nex-gold/[0.04]">
      <div className="flex justify-between gap-3 px-3 py-2 text-xs">
        <button type="button" onClick={toggle} data-testid={`register-batch-toggle-${b.id}`} className="text-left flex gap-1.5 min-w-0">
          {open ? <ChevronDown size={13} className="shrink-0 mt-0.5 text-nex-gold" /> : <ChevronRight size={13} className="shrink-0 mt-0.5 text-nex-gold" />}
          <span className="min-w-0"><span className="text-nex-muted">{b.date}</span> · <span className="text-nex-gold">{dep ? "Deposit" : "Reimbursement check"}{b.check_number ? ` · ${dep ? "slip" : ""} #${b.check_number}` : ""}</span>
            <span className="text-nex-silver block truncate" data-testid={`register-batch-memo-${b.id}`}>{b.memo}</span>
            <span className="text-nex-muted block">{b.count} {dep ? "items" : "bills"} · {open ? "hide" : "show"} them</span></span>
        </button>
        <span className="flex items-start gap-2 shrink-0">
          {onUndo && <button type="button" onClick={() => onUndo(b)} data-testid={`register-batch-undo-${b.id}`}
            className="px-2 py-0.5 text-[10px] font-mono uppercase border border-amber-400/40 text-amber-200 hover:bg-amber-500/10 rounded-sm">Undo batch</button>}
          <span className={`tabular-nums ${dep ? "text-emerald-300" : "text-red-300"}`} data-testid={`register-batch-total-${b.id}`}>{fmtUsd(b.total)}<span className="text-nex-muted block text-right">{fmtUsd(rows[0]?.balance_after)}</span></span>
          <label className={`flex flex-col items-center gap-0.5 ${onClear ? "cursor-pointer" : "opacity-60"}`}>
            <input type="checkbox" checked={cleared} disabled={!onClear} onChange={(e) => onClear(b, e.target.checked)} data-testid={`register-batch-cleared-${b.id}`} className="h-4 w-4 accent-emerald-400 cursor-pointer" />
            <span className={`text-[8px] font-mono uppercase ${cleared ? "text-emerald-300" : "text-nex-muted"}`}>{cleared ? "Cleared" : "Clear"}</span>
          </label>
        </span>
      </div>
      {open && <div className="pl-5 border-l-2 border-nex-gold/30 ml-3" data-testid={`register-batch-rows-${b.id}`}>{children}</div>}
    </div>
  );
};

/** Super admin: pick money-out lines, then name the one check that paid them. */
export const BatchForm = ({ kind, accountId, picked, total, onDone, onCancel }) => {
  const dep = kind === "deposit";
  const [f, setF] = useState({ memo: "", check_number: "", date: "" });
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await apiClient.post("/fin/cash/batches", { kind, account_id: accountId, row_ids: picked, memo: f.memo, check_number: f.check_number, date: f.date || null });
      toast.success(dep ? `Batched ${picked.length} items into one deposit · ${fmtUsd(total)}` : `Batched ${picked.length} bills into one check · ${fmtUsd(total)}`); onDone();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const inp = "bg-black/40 border border-white/15 px-2 py-1 text-xs text-white rounded-sm";
  return (
    <div className="border border-nex-gold/40 bg-nex-gold/[0.05] p-2 mb-1 space-y-2 text-xs" data-testid="register-batch-form">
      <div className="flex items-center gap-2 text-nex-gold"><Layers size={13} /> {dep ? "Deposit batch · tick the money-in lines below ·" : "Reimbursement batch · tick the bills below ·"} <span data-testid="register-batch-picked">{picked.length} picked · {fmtUsd(total)}</span></div>
      <div className="flex flex-wrap gap-2">
        <input value={f.memo} onChange={(e) => setF({ ...f, memo: e.target.value })} placeholder={dep ? "Memo, e.g. Paychecks deposit 11/14" : "Memo, e.g. Will reimbursement"} data-testid="register-batch-memo" className={`${inp} flex-1 min-w-[160px]`} />
        <input value={f.check_number} onChange={(e) => setF({ ...f, check_number: e.target.value })} placeholder={dep ? "Deposit slip #" : "Check #"} data-testid="register-batch-check" className={`${inp} w-24`} />
        <input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} title={dep ? "Deposit date (defaults to the latest item)" : "Check date (defaults to the latest bill)"} data-testid="register-batch-date" className={`${inp} [color-scheme:dark]`} />
      </div>
      <div className="flex gap-2">
        <button type="button" disabled={busy || picked.length < 2 || f.memo.trim().length < 2} onClick={go} data-testid="register-batch-save" className="tick-btn-primary text-xs !py-1 !px-3 inline-flex items-center gap-1">{busy && <Loader2 size={12} className="animate-spin" />} {dep ? "Make one deposit" : "Make one check"}</button>
        <button type="button" onClick={onCancel} data-testid="register-batch-cancel" className="px-3 py-1 border border-white/15 text-nex-muted hover:text-white rounded-sm">Cancel</button>
      </div>
      <p className="text-nex-muted">Each {dep ? "item" : "bill"} stays on the ledger with its own amount. The balance doesn't change; they're just shown as one {dep ? "deposit" : "check"}.</p>
    </div>
  );
};
