import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field, Empty, Loading } from "@/components/nds/windows/finance/parts";

const r2 = (n) => Math.round(n * 100) / 100;
const useWaiting = (employer = "") => {
  const [d, setD] = useState(null);
  const load = () => finApi.get("/vendor-checks/waiting", employer ? { employer } : {}).then(setD).catch((e) => setD({ error: finErr(e) }));
  useEffect(() => { load(); }, [employer]); // eslint-disable-line react-hooks/exhaustive-deps
  return [d, load];
};

/** Paychecks still waiting on the employer's check — sortable, filter by employer. */
export function WaitingList() {
  const [emp, setEmp] = useState("");
  const [sort, setSort] = useState("days_waiting");
  const [d] = useWaiting();
  if (!d) return <Loading testid="flow-waiting-loading" />;
  if (d.error) return <p className="text-sm text-red-300">{d.error}</p>;
  const rows = d.rows.filter((x) => !emp || x.employer === emp).sort((a, b) => (sort === "resident_name" || sort === "employer" ? String(a[sort]).localeCompare(String(b[sort])) : b[sort] - a[sort]));
  return (
    <div className="space-y-3" data-testid="flow-waiting">
      <div className="flex flex-wrap gap-2 items-center text-xs">
        <span className="text-amber-200" data-testid="flow-waiting-total">Waiting on vendor payment {money(rows.reduce((s, x) => s + x.amount, 0))} · {rows.length} paychecks</span>
        <select value={emp} onChange={(e) => setEmp(e.target.value)} data-testid="flow-waiting-employer" className={`${field} py-1`}><option value="">All employers</option>{d.employers.map((x) => <option key={x}>{x}</option>)}</select>
        <select value={sort} onChange={(e) => setSort(e.target.value)} data-testid="flow-waiting-sort" className={`${field} py-1`}>
          <option value="days_waiting">Longest waiting</option><option value="amount">Largest amount</option><option value="resident_name">Resident</option><option value="employer">Employer</option></select>
      </div>
      {!rows.length ? <Empty testid="flow-waiting-empty">Nothing is waiting on a vendor check.</Empty> : rows.map((x) => (
        <div key={x.id} data-testid={`flow-waiting-row-${x.id}`} className="grid grid-cols-[1fr_auto] gap-2 border-b border-white/5 py-2 text-sm">
          <div><div className="text-nex-silver">{x.resident_name} · <span className="text-nex-muted">{x.employer || "—"}</span></div>
            <div className="text-[11px] text-nex-muted">Pay period {x.pay_period_start} → {x.pay_period_end} · waiting {x.days_waiting} day{x.days_waiting === 1 ? "" : "s"}</div></div>
          <div className="font-mono text-amber-200">{money(x.amount)}</div>
        </div>))}
    </div>
  );
}

/** Record a vendor check: oldest waiting paychecks for that employer are pre-picked to match the amount. */
export function RecordCheck({ onDone, isSuper }) {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
  const [f, setF] = useState({ amount: "", check_date: today, employer: "", check_number: "", note: "" });
  const [sel, setSel] = useState([]);
  const [busy, setBusy] = useState(false);
  const [d, load] = useWaiting(f.employer);
  const [checks, setChecks] = useState([]);
  const loadChecks = () => finApi.get("/vendor-checks").then((x) => setChecks(x.checks)).catch(() => {});
  useEffect(() => { loadChecks(); }, []);
  const rows = useMemo(() => d?.rows || [], [d]);
  const amt = r2(Number(f.amount) || 0);
  useEffect(() => {  // oldest first until the check amount is reached
    let left = amt; const pick = [];
    for (const x of rows) { if (left <= 0.004) break; if (x.amount <= left + 0.004) { pick.push(x.id); left = r2(left - x.amount); } }
    setSel(pick);
  }, [amt, rows]);
  const total = r2(rows.filter((x) => sel.includes(x.id)).reduce((s, x) => s + x.amount, 0));
  const match = amt > 0 && Math.abs(total - amt) < 0.005;
  const letters = (f.note.match(/[A-Za-z]/g) || []).length;
  const save = async (withDiff) => {
    if (busy) return; setBusy(true);
    try {
      await finApi.post("/vendor-checks", { amount: amt, check_date: f.check_date, employer: f.employer.trim(), check_number: f.check_number.trim(), paycheck_ids: sel, note: f.note.trim(), with_difference: withDiff });
      toast.success("Vendor check recorded · paychecks marked Received"); setF({ ...f, amount: "", check_number: "", note: "" }); load(); loadChecks(); onDone?.();
    } catch (e) { toast.error(finErr(e)); load(); } finally { setBusy(false); }
  };
  const reverse = async (c) => {
    const reason = window.prompt("Why reverse this check? (5+ letters)");
    if (!reason) return;
    try { await finApi.post(`/vendor-checks/${c.id}/reverse`, { reason }); toast.success("Check reversed · paychecks back to Waiting"); load(); loadChecks(); onDone?.(); } catch (e) { toast.error(finErr(e)); }
  };
  const L = (l, el) => <label className="text-xs text-nex-muted space-y-1 block">{l}{el}</label>;
  return (
    <div className="space-y-4" data-testid="flow-vendor-check">
      <div className="grid gap-2 sm:grid-cols-4">
        {L("Check amount $", <input type="number" min="0.01" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} data-testid="vc-amount" className={`${field} w-full`} />)}
        {L("Check date", <input type="date" max={today} value={f.check_date} onChange={(e) => setF({ ...f, check_date: e.target.value })} data-testid="vc-date" className={`${field} w-full`} />)}
        {L("Employer / vendor", <input list="vc-employers" value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value })} data-testid="vc-employer" className={`${field} w-full`} />)}
        {L("Check number (optional)", <input value={f.check_number} onChange={(e) => setF({ ...f, check_number: e.target.value })} data-testid="vc-number" className={`${field} w-full`} />)}
        <datalist id="vc-employers">{(d?.employers || []).map((x) => <option key={x} value={x} />)}</datalist>
      </div>
      <div className={`text-sm font-mono ${match ? "text-emerald-300" : "text-amber-200"}`} data-testid="vc-selected">Selected {money(total)} of check {money(amt)}</div>
      <p className="text-[11px] text-nex-muted" data-testid="vc-self-pay-note">Only self-pay employers are listed. Residents whose employer is billed through TEA invoicing are paid by the invoice payment, so they never appear here.</p>
      <div className="max-h-72 overflow-y-auto border border-white/10 rounded-sm" data-testid="vc-list">
        {!d ? <Loading testid="vc-loading" /> : !rows.length ? <Empty testid="vc-empty">No waiting paychecks{f.employer ? " for this employer" : ""}.</Empty> : rows.map((x) => (
          <label key={x.id} className="flex items-center gap-2 px-3 py-1.5 border-b border-white/5 text-sm cursor-pointer" data-testid={`vc-row-${x.id}`}>
            <input type="checkbox" checked={sel.includes(x.id)} onChange={() => setSel((s) => (s.includes(x.id) ? s.filter((k) => k !== x.id) : [...s, x.id]))} className="accent-amber-400" data-testid={`vc-check-${x.id}`} />
            <span className="flex-1 text-nex-silver">{x.resident_name} <span className="text-nex-muted text-xs">· {x.employer} · {x.pay_period_start} → {x.pay_period_end} · {x.days_waiting}d</span></span>
            <span className="font-mono text-nex-silver">{money(x.amount)}</span></label>))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={!match || busy || !f.employer.trim()} onClick={() => save(false)} data-testid="vc-confirm" className={`${btnGold} disabled:opacity-40`}>{busy ? "Saving…" : "Confirm"}</button>
        {!match && amt > 0 && sel.length > 0 && <>
          <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder="Why it doesn't match (5+ letters)" data-testid="vc-note" className={`${field} flex-1 min-w-[220px]`} />
          <button type="button" disabled={letters < 5 || busy || !f.employer.trim()} onClick={() => save(true)} data-testid="vc-confirm-diff" className={`${btnGold} disabled:opacity-40`}>Record with difference {money(r2(amt - total))}</button></>}
      </div>
      {checks.length > 0 && <div className="space-y-1" data-testid="vc-history"><div className="nds-label-dim text-[10px]">Recorded checks</div>
        {checks.map((c) => (
          <div key={c.id} data-testid={`vc-hist-${c.id}`} className="flex items-center gap-2 text-xs border-b border-white/5 py-1">
            <span className="flex-1 text-nex-silver">{c.check_date} · {c.employer}{c.check_number ? ` #${c.check_number}` : ""} · {money(c.amount)}{c.variance ? ` · difference ${money(c.variance)}` : ""} · <span className={c.status === "recorded" ? "text-emerald-300" : "text-nex-muted"}>{c.status}</span></span>
            {isSuper && c.status === "recorded" && <button type="button" onClick={() => reverse(c)} data-testid={`vc-reverse-${c.id}`} className="text-red-300 hover:underline">Reverse</button>}
          </div>))}</div>}
    </div>
  );
}
