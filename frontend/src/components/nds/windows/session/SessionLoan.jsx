import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { HandCoins, Loader2 } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

/** Session-only Loan section: add to the resident's loan balance or record a repayment, each with a note. Hidden without the Loans permission. */
export default function SessionLoan({ residentId, checkinId }) {
  const [data, setData] = useState(null);
  const [f, setF] = useState({ kind: "add", amount: "", note: "" });
  const [busy, setBusy] = useState(false);
  const load = () => finApi.get(`/loans/${residentId}`).then(setData).catch((e) => setData(e?.response?.status === 403 ? false : null));
  useEffect(() => { load(); }, [residentId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (data === false || data === null) return null;
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const ok = Number(f.amount) > 0 && f.note.trim() && (f.kind === "add" || Number(f.amount) <= data.balance);
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      setData(await finApi.post(`/loans/${residentId}`, { ...f, amount: Number(f.amount), checkin_id: checkinId }));
      toast.success(f.kind === "add" ? "Added to loan balance" : "Loan repayment recorded");
      setF({ kind: f.kind, amount: "", note: "" });
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  return (
    <section className="p-3 border border-white/10 rounded-sm space-y-2" data-testid="ss-loan">
      <div className="flex items-center gap-2">
        <HandCoins className="h-4 w-4 text-nex-gold" /><span className="text-sm text-nex-silver font-medium">Loan</span>
        <span className="ml-auto font-mono text-sm text-nex-gold" data-testid="ss-loan-balance">{money(data.balance)} owed</span>
      </div>
      <form onSubmit={save} className="grid grid-cols-1 sm:grid-cols-[auto_120px_1fr_auto] gap-2" data-testid="ss-loan-form">
        <div className="flex gap-1">
          {[["add", "Add to loan"], ["repay", "Repayment"]].map(([k, l]) => (
            <button key={k} type="button" onClick={() => setF((x) => ({ ...x, kind: k }))} data-testid={`ss-loan-kind-${k}`}
              className={`px-2.5 py-1 border rounded-sm font-mono text-[10px] uppercase tracking-[0.12em] ${f.kind === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/15 text-nex-muted"}`}>{l}</button>))}
        </div>
        <input type="number" min="0.01" step="0.01" value={f.amount} onChange={set("amount")} placeholder="Amount" data-testid="ss-loan-amount" className={field} />
        <input value={f.note} onChange={set("note")} placeholder="Note (required) — what it's for" data-testid="ss-loan-note" className={field} />
        <button type="submit" disabled={busy || !ok} data-testid="ss-loan-submit" className={btnGold}>{busy ? <Loader2 className="h-3 w-3 animate-spin" /> : "Save"}</button>
      </form>
      {f.kind === "repay" && Number(f.amount) > data.balance && <p className="text-[11px] text-amber-200" data-testid="ss-loan-over">Repayment is more than the {money(data.balance)} owed.</p>}
      {data.rows.length > 0 && <ul className="pt-2 border-t border-white/10 space-y-1" data-testid="ss-loan-history">
        {data.rows.slice(0, 10).map((t) => (
          <li key={t.id} className="text-[11px] text-nex-muted break-words" data-testid={`ss-loan-row-${t.id}`}>
            {new Date(t.created_at).toLocaleDateString()} · {t.direction === "debit" ? "+" : "−"}{money(t.amount)} {t.direction === "debit" ? "added" : "repaid"} · {t.reason || t.description} · {t.created_by?.name || "—"}
          </li>))}
      </ul>}
    </section>
  );
}
