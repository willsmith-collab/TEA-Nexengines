import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import { fmtUsd } from "./FinanceLayout";

const k = (n) => (n || "").trim().toLowerCase().replace(/\s+/g, " ");
const inp = "input-industrial text-xs w-full";

export function useDebt() {
  const [d, setD] = useState({ rows: [], total: 0 });
  const load = useCallback(() => apiClient.get("/fin/recurring/debt").then((r) => setD(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  const byKey = Object.fromEntries(d.rows.map((x) => [x.key, x]));
  return { ...d, load, find: (name) => byKey[k(name)] };
}

export function TotalDebt({ debt, bills }) {
  const [open, setOpen] = useState(false);
  const shown = new Set((bills || []).map((b) => k(b.vendor_name)));
  const hidden = debt.rows.filter((d) => !shown.has(d.key));
  const hiddenSum = hidden.reduce((s, d) => s + d.balance, 0);
  const remove = async (d) => {
    if (!window.confirm(`Remove the ${fmtUsd(d.balance)} balance for ${d.vendor_name} from Total debt?`)) return;
    try { await apiClient.delete(`/fin/recurring/debt/${d.id}`); toast.success("Balance removed"); debt.load(); } catch (err) { toast.error(formatApiError(err)); }
  };
  return (
    <div className="relative">
      <button type="button" onClick={() => setOpen(!open)} data-testid="bills-total-debt" className="flex items-baseline gap-2 px-3 py-1.5 border border-red-400/40 bg-red-500/5 hover:border-red-300">
        <span className="mono-body text-[10px] uppercase tracking-[0.15em] text-nex-chrome">Total debt</span>
        <span data-testid="bills-total-debt-amount" className="font-semibold text-red-200 tabular-nums">{fmtUsd(debt.total)}</span>
        <span className="mono-body text-[9px] text-nex-muted underline">{debt.rows.length} balances</span>
      </button>
      {open && <div data-testid="total-debt-breakdown" className="absolute right-0 z-30 mt-2 w-[26rem] max-h-[28rem] overflow-auto p-3 border border-nex-border bg-black/95 text-xs">
        <p className="mono-body text-[10px] text-nex-muted mb-2">Every saved balance. Rows marked "not in this list" have no bill on the rows below, so they're in the total but you won't see them when you add up the Balance column.</p>
        {hidden.length > 0 && <p data-testid="total-debt-hidden-sum" className="mb-2 text-amber-300">Not in this list: {hidden.length} balances · {fmtUsd(hiddenSum)}</p>}
        {debt.rows.map((d) => (
          <div key={d.id} data-testid={`total-debt-row-${d.id}`} className="flex items-center justify-between gap-2 py-1 border-t border-nex-border/40">
            <span className="truncate">{d.vendor_name}{!shown.has(d.key) && <span className="ml-1 text-amber-300 text-[9px]">not in this list</span>}
              <span className="block mono-body text-[9px] text-nex-muted">as of {d.as_of}</span></span>
            <span className="flex items-center gap-2 shrink-0">
              <span className="tabular-nums text-red-200">{fmtUsd(d.balance)}</span>
              <button type="button" onClick={() => remove(d)} data-testid={`total-debt-remove-${d.id}`} className="text-[9px] text-nex-muted hover:text-red-300">Remove</button>
            </span>
          </div>
        ))}
      </div>}
    </div>
  );
}

function Editor({ name, d, onSaved, onClose }) {
  const [f, setF] = useState({ balance: d ? String(d.balance) : "", as_of: d?.as_of || new Date().toLocaleDateString("en-CA"), apr: d?.apr ?? "", per_diem: d?.per_diem ?? "" });
  const [busy, setBusy] = useState(false);
  const set = (x) => (e) => setF({ ...f, [x]: e.target.value });
  const save = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      await apiClient.put("/fin/recurring/debt", { vendor_name: name, balance: Number(f.balance), as_of: f.as_of, apr: f.apr === "" ? null : Number(f.apr), per_diem: f.per_diem === "" ? null : Number(f.per_diem) });
      toast.success(`${name} balance saved`); onSaved(); onClose();
    } catch (err) { toast.error(formatApiError(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={save} data-testid="debt-balance-editor" className="mt-2 p-2 border border-nex-border bg-black/60 space-y-1.5 w-56 text-left">
      <label className="block"><span className="mono-body text-[9px] text-nex-muted">Balance</span>
        <input required type="number" min="0" step="0.01" value={f.balance} onChange={set("balance")} className={inp} data-testid="debt-balance-input" /></label>
      <label className="block"><span className="mono-body text-[9px] text-nex-muted">As of (statement date)</span>
        <input required type="date" value={f.as_of} onChange={set("as_of")} className={inp} data-testid="debt-asof-input" /></label>
      <div className="grid grid-cols-2 gap-1.5">
        <label><span className="mono-body text-[9px] text-nex-muted">Rate % / yr</span>
          <input type="number" min="0" step="0.001" value={f.apr} onChange={set("apr")} className={inp} data-testid="debt-apr-input" /></label>
        <label><span className="mono-body text-[9px] text-nex-muted">or per diem $</span>
          <input type="number" min="0" step="0.0001" value={f.per_diem} onChange={set("per_diem")} className={inp} data-testid="debt-perdiem-input" /></label>
      </div>
      <p className="mono-body text-[9px] text-nex-muted">Each payment: interest since the last date comes off first, the rest lowers the balance.</p>
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} className="text-[10px] text-nex-muted hover:text-white" data-testid="debt-balance-cancel">Cancel</button>
        <button type="submit" disabled={busy} className="tick-btn-primary text-[10px] !py-1 !px-2" data-testid="debt-balance-save">{busy ? "Saving…" : "Save"}</button>
      </div>
    </form>
  );
}

export function BalanceCell({ bill, debt }) {
  const [open, setOpen] = useState(false);
  const d = debt.find(bill.vendor_name);
  return (
    <td className="px-4 py-3 text-right align-top" data-testid={`bill-balance-${bill.id}`}>
      <button type="button" onClick={() => setOpen(!open)} data-testid={`bill-balance-btn-${bill.id}`} className="text-right hover:text-nex-gold">
        {d ? <>
          <span className="block font-medium text-red-200 tabular-nums">{fmtUsd(d.balance)}</span>
          <span className="block mono-body text-[9px] text-nex-muted">as of {d.as_of}{d.per_diem ? ` · ${fmtUsd(d.per_diem)}/day` : d.apr ? ` · ${d.apr}%` : ""}</span>
        </> : <span className="mono-body text-[10px] text-nex-muted">+ Add balance</span>}
      </button>
      {open && <Editor name={bill.vendor_name} d={d} onSaved={debt.load} onClose={() => setOpen(false)} />}
    </td>
  );
}
