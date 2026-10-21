import React, { createContext, useContext, useEffect, useState } from "react";
import { finApi, money } from "@/lib/financeApi";
import { field } from "@/components/nds/windows/finance/parts";

/** The open sit-down session (check-in id); loans can only be changed while one is open. */
export const SessionCtx = createContext(null);
export const useSessionCheckin = () => useContext(SessionCtx);

/** Loan balance owed, or false when there's no open session / no Loans permission. */
export function useLoan(residentId) {
  const checkinId = useSessionCheckin();
  const [balance, setBalance] = useState(false);
  const load = () => (checkinId ? finApi.get(`/loans/${residentId}`).then((d) => setBalance(d.balance)).catch(() => setBalance(false)) : setBalance(false));
  useEffect(() => { load(); }, [residentId, checkinId]); // eslint-disable-line react-hooks/exhaustive-deps
  return { checkinId, balance, reload: load };
}

export const postLoan = (residentId, checkinId, loan, note) => finApi.post(`/loans/${residentId}`, { kind: loan.kind, amount: Number(loan.amount), note, checkin_id: checkinId });

/** Loan row inside the paycheck correction form: add to the loan or record a repayment; the form's reason is the note. */
export function LoanFields({ id, balance, loan, setLoan }) {
  const over = loan.kind === "repay" && Number(loan.amount) > balance;
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid={`fin-loan-fields-${id}`}>
      <span className="nds-label-dim text-[9px]">Loan</span>
      {[["add", "Add to loan"], ["repay", "Repayment"]].map(([k, l]) => (
        <button key={k} type="button" onClick={() => setLoan((x) => ({ ...x, kind: k }))} data-testid={`fin-loan-kind-${k}-${id}`}
          className={`px-2.5 py-1 border rounded-sm font-mono text-[10px] uppercase tracking-[0.12em] ${loan.kind === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/15 text-nex-muted"}`}>{l}</button>))}
      <input type="number" min="0" step="0.01" value={loan.amount} onChange={(e) => setLoan((x) => ({ ...x, amount: e.target.value }))} placeholder="Amount"
        data-testid={`fin-loan-amount-${id}`} className={`${field} w-28`} />
      <span className="font-mono text-[10px] text-nex-muted" data-testid={`fin-loan-balance-${id}`}>Balance {money(balance)} owed</span>
      {over && <span className="text-[11px] text-amber-200" data-testid={`fin-loan-over-${id}`}>More than the balance owed</span>}
    </div>
  );
}
