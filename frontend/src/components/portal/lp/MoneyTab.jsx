import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { lpApi, lpErr, money, day, card, h2, input, btn, ghost } from "@/components/portal/lp/lpApi";

const BUCKETS = [["checking", "Checking"], ["savings", "Savings"], ["loan", "Loan"], ["escrow", "Escrow"]];

function Balances({ d }) {
  return (
    <div className="grid grid-cols-2 gap-2" data-testid="money-balances">
      {BUCKETS.map(([k, label]) => (
        <div key={k} className={card} data-testid={`money-balance-${k}`}>
          <div className="text-[10px] uppercase tracking-[0.2em] text-white/50">{label}</div>
          <div className={`text-xl font-semibold ${d.balances[k] < 0 ? "text-red-300" : "text-white"}`}>{money(d.balances[k])}</div>
        </div>
      ))}
    </div>
  );
}

function Withdraw({ api, savings, onDone }) {
  const [f, setF] = useState({ amount: "", reason: "" });
  const [busy, setBusy] = useState(false);
  const send = async (e) => {
    e.preventDefault(); setBusy(true);
    try { await api.post("/portal/savings/request-withdrawal", { amount: Number(f.amount), reason: f.reason }); toast.success("Request sent — staff will review it"); setF({ amount: "", reason: "" }); onDone(); }
    catch (err) { toast.error(lpErr(err)); } finally { setBusy(false); }
  };
  return (
    <section className={`${card} space-y-3`} data-testid="money-savings">
      <div className="flex items-baseline justify-between"><h2 className={h2}>Savings</h2><span className="text-sm text-white/60">Available <b data-testid="money-savings-available" className="text-white">{money(savings.available)}</b></span></div>
      <form onSubmit={send} className="grid gap-2 sm:grid-cols-[120px_1fr_auto]">
        <input data-testid="money-withdraw-amount" className={input} type="number" min="1" step="0.01" placeholder="Amount" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} required />
        <input data-testid="money-withdraw-reason" className={input} placeholder="What it's for" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} required />
        <button data-testid="money-withdraw-submit" className={btn} disabled={busy}>Request</button>
      </form>
      <ul className="divide-y divide-white/5 text-sm" data-testid="money-withdraw-history">
        {savings.requests.slice(0, 8).map((x) => (
          <li key={x.id} className="flex justify-between py-2"><span className="truncate">{day(x.created_at)} · {x.reason || x.request_type}</span><span className="text-white/60 shrink-0 ml-2">{money(x.amount)} · <span className={x.status === "pending" ? "text-amber-300" : x.status === "approved" ? "text-emerald-300" : "text-white/50"}>{x.status}</span></span></li>
        ))}
        {!savings.requests.length && <li className="py-2 text-white/40">No withdrawal requests yet.</li>}
      </ul>
    </section>
  );
}

function Paychecks({ api, rows, onDone }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ pay_period_start: "", pay_period_end: "", employer: "", gross_amount: "" });
  const send = async (e) => {
    e.preventDefault();
    try { await api.post("/portal/resident/financials/paychecks", { ...f, gross_amount: Number(f.gross_amount) }); toast.success("Paycheck sent for staff to verify"); setOpen(false); setF({ pay_period_start: "", pay_period_end: "", employer: "", gross_amount: "" }); onDone(); }
    catch (err) { toast.error(lpErr(err)); }
  };
  return (
    <section className={`${card} space-y-3`} data-testid="money-paychecks">
      <div className="flex items-center justify-between"><h2 className={h2}>Paychecks</h2><button type="button" data-testid="money-paycheck-add" className={ghost} onClick={() => setOpen((o) => !o)}>{open ? "Cancel" : "Report a paycheck"}</button></div>
      {open && (
        <form onSubmit={send} className="grid gap-2 sm:grid-cols-2" data-testid="money-paycheck-form">
          <label className="text-xs text-white/50">Period start<input type="date" className={input} required value={f.pay_period_start} onChange={(e) => setF({ ...f, pay_period_start: e.target.value })} data-testid="money-paycheck-start" /></label>
          <label className="text-xs text-white/50">Period end<input type="date" className={input} required value={f.pay_period_end} onChange={(e) => setF({ ...f, pay_period_end: e.target.value })} data-testid="money-paycheck-end" /></label>
          <input className={input} placeholder="Employer" value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value })} data-testid="money-paycheck-employer" />
          <input className={input} type="number" min="0.01" step="0.01" placeholder="Gross amount" required value={f.gross_amount} onChange={(e) => setF({ ...f, gross_amount: e.target.value })} data-testid="money-paycheck-gross" />
          <button className={`${btn} sm:col-span-2`} data-testid="money-paycheck-submit">Send paycheck</button>
        </form>
      )}
      <ul className="divide-y divide-white/5 text-sm">
        {rows.slice(0, 10).map((p) => (
          <li key={p.id} className="flex justify-between py-2" data-testid={`money-paycheck-${p.id}`}><span className="truncate">{day(p.pay_period_end)} · {p.employer || "Paycheck"}</span><span className="text-white/60 shrink-0 ml-2">{money(p.gross_amount)} · {String(p.status).replace(/_/g, " ")}</span></li>
        ))}
        {!rows.length && <li className="py-2 text-white/40">No paychecks yet.</li>}
      </ul>
    </section>
  );
}

function Expenses({ api, d, onDone }) {
  const [f, setF] = useState({ amount: "", category: "food", note: "" });
  const send = async (e) => {
    e.preventDefault();
    try { await api.post("/portal/resident/financials/expenses", { ...f, amount: Number(f.amount) }); toast.success("Expense logged"); setF({ amount: "", category: f.category, note: "" }); onDone(); }
    catch (err) { toast.error(lpErr(err)); }
  };
  const remove = async (id) => {
    if (!window.confirm("Remove this expense?")) return;
    try { await api.del(`/portal/resident/financials/expenses/${id}`); toast.success("Expense removed"); onDone(); } catch (err) { toast.error(lpErr(err)); }
  };
  return (
    <section className={`${card} space-y-3`} data-testid="money-expenses">
      <div className="flex items-baseline justify-between"><h2 className={h2}>Expenses</h2><span className="text-sm text-white/60">This month <b data-testid="money-expenses-month" className="text-white">{money(d.this_month_total)}</b></span></div>
      <form onSubmit={send} className="grid gap-2 grid-cols-2 sm:grid-cols-[110px_140px_1fr_auto]">
        <input className={input} type="number" min="0.01" step="0.01" placeholder="Amount" required value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} data-testid="money-expense-amount" />
        <select className={input} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} data-testid="money-expense-category">
          {d.categories.map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}
        </select>
        <input className={`${input} col-span-2 sm:col-span-1`} placeholder="Note" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} data-testid="money-expense-note" />
        <button className={`${btn} col-span-2 sm:col-span-1`} data-testid="money-expense-submit">Add</button>
      </form>
      <ul className="divide-y divide-white/5 text-sm">
        {d.expenses.slice(0, 15).map((x) => (
          <li key={x.id} className="flex items-center justify-between py-2" data-testid={`money-expense-${x.id}`}>
            <span className="truncate">{day(x.spent_on)} · {x.category}{x.note ? ` · ${x.note}` : ""}</span>
            <span className="flex items-center gap-2 shrink-0 ml-2">{money(x.amount)}<button type="button" onClick={() => remove(x.id)} data-testid={`money-expense-delete-${x.id}`} className="text-white/40 hover:text-red-300 text-xs">remove</button></span>
          </li>
        ))}
        {!d.expenses.length && <li className="py-2 text-white/40">Nothing logged yet.</li>}
      </ul>
    </section>
  );
}

export default function MoneyTab({ token }) {
  const api = lpApi(token);
  const [s, setS] = useState(null);
  const load = useCallback(() => Promise.all([
    api.get("/portal/resident/financials/v2"), api.get("/portal/resident/savings"), api.get("/portal/resident/financials/paychecks"), api.get("/portal/resident/financials/expenses"),
  ]).then(([o, sv, p, x]) => setS({ o, sv, p: p.paychecks, x })).catch((e) => toast.error(lpErr(e))), [token]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);
  if (!s) return <p className="text-white/50 text-sm">Loading your money…</p>;
  return (
    <div className="space-y-4" data-testid="tab-money">
      <Balances d={s.o} />
      <Withdraw api={api} savings={s.sv} onDone={load} />
      <Paychecks api={api} rows={s.p} onDone={load} />
      <Expenses api={api} d={s.x} onDone={load} />
    </div>
  );
}
