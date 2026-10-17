import React, { useEffect, useState } from "react";
import axios from "axios";
import { finApi, money } from "@/lib/financeApi";
import { PaycheckRow } from "@/components/nds/windows/finance/PaychecksTab";

const fmt = (iso) => (iso ? new Date(iso).toLocaleDateString() : "—");
const words = (s) => (s ? String(s).replace(/_/g, " ") : "—");
const labelCls = "font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted mb-2";
const BUCKETS = [["checking", "Cash in Hand"], ["savings", "Savings"], ["loan", "Loan"], ["escrow", "Housing escrow"], ["program_fee", "Program fee"]];

const Section = ({ title, testId, children }) => (
  <div data-testid={testId} className="space-y-2"><div className={labelCls}>{title}</div>{children}</div>
);
const Empty = ({ children }) => <p className="text-sm text-nex-muted">{children}</p>;
const Line = ({ testId, main, sub, right }) => (
  <div data-testid={testId} className="flex items-start gap-2 border-b border-white/5 py-1">
    <div className="flex-1"><div className="text-sm text-nex-silver">{main}</div>{sub && <div className="text-xs text-nex-muted">{sub}</div>}</div>
    {right && <div className="font-mono text-sm text-nex-gold">{right}</div>}
  </div>
);

const Collapsible = ({ label, testId, children }) => {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button data-testid={`${testId}-toggle`} onClick={() => setOpen((o) => !o)} className="text-sm text-nex-silver hover:text-white transition-colors">
        {label} · {open ? "Hide ▲" : "Show ▼"}
      </button>
      {open && <div data-testid={`${testId}-list`} className="mt-2">{children}</div>}
    </div>
  );
};

const Gap = ({ s }) => (
  <div data-testid="financial-gross-gap" className="border border-yellow-400/30 bg-yellow-400/[0.04] p-3 space-y-1 text-xs">
    <div className="text-sm text-yellow-200">Gross-pay gap with the old portal: {money(s.gross_gap)}</div>
    <div className="text-nex-muted">Live paychecks ({s.live_paychecks.count}): {money(s.live_paychecks.gross)} gross · rent {money(s.live_paychecks.rent)} · case management {money(s.live_paychecks.case_management)}</div>
    <div className="text-nex-muted">Old portal all-time: {money(s.old_portal.gross_earnings_all_time)} gross · rent {money(s.old_portal.rent_paid_all_time)} · case management {money(s.old_portal.case_mgt_paid_all_time)}</div>
  </div>
);

export default function FinancialTab({ resident, focus }) {
  const [d, setD] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const rid = resident.id;
    Promise.all([
      finApi.get(`/residents/${rid}/balances`).catch(() => null),
      finApi.get(`/residents/${rid}/ledger`, { page_size: 200 }).catch(() => null),
      finApi.get("/paychecks", { resident_id: rid }).catch(() => ({ paychecks: [] })),
      finApi.get("/savings/requests", { resident_id: rid }).catch(() => ({ requests: [] })),
      finApi.get(`/residents/${rid}/legacy`).catch(() => ({})),
      axios.get(`${process.env.REACT_APP_BACKEND_URL}/api/lp/residents/${rid}/financial/expenses`,
        { headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } }).then((r) => r.data).catch(() => ({ expenses: [] })),
    ]).then(([b, l, p, s, g, x]) => setD({ balances: b?.balances || {}, ledger: l, paychecks: p.paychecks, requests: s.requests, legacy: g, expenses: x }));
  }, [resident.id, tick]);
  if (!d) return <p data-testid="financial-loading" className="text-sm text-nex-muted">Loading…</p>;
  const rows = d.ledger?.items || d.ledger?.rows || d.ledger?.transactions || [];
  const payouts = d.legacy?.session_payouts || [];
  return (
    <div data-testid="financial-tab" className="space-y-6">
      <p className="text-[11px] text-nex-muted">Read-only · everything here comes from the Finance Engine. Staff edit and approve money there.</p>
      <Section title="Balances" testId="financial-balances">
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          {BUCKETS.map(([k, l]) => (
            <div key={k} data-testid={`financial-balance-${k}`} className="border border-white/10 p-2">
              <div className="font-mono text-[9px] uppercase text-nex-muted">{l}</div>
              <div className="font-mono text-sm text-nex-gold">{money(d.balances[k] || 0)}</div>
            </div>
          ))}
        </div>
      </Section>
      {focus?.paycheckId && d.paychecks.some((p) => p.id === focus.paycheckId) && (
        <Section title="Editing paycheck" testId="financial-focus-paycheck">
          <ul className="border border-nex-gold/40 rounded-sm"><PaycheckRow pc={d.paychecks.find((p) => p.id === focus.paycheckId)} inCampus startEditing onChanged={() => { setTick((n) => n + 1); window.dispatchEvent(new CustomEvent("fin:paycheck-logged")); }} /></ul>
        </Section>
      )}
      {d.legacy?.summary && <Gap s={d.legacy.summary} />}
      <Section title={`Paychecks · ${d.paychecks.length}`} testId="financial-paychecks">
        {d.paychecks.length ? d.paychecks.map((p) => (
          <Line key={p.id} testId={`financial-paycheck-${p.id}`} right={money(p.gross_amount)}
            main={<>{p.pay_period_start} → {p.pay_period_end} · <span className={p.status === "flagged" ? "text-red-300" : ""}>{words(p.status)}</span>{p.legacy_import ? " · imported" : ""}</>}
            sub={`Rent ${money(p.split.rent)} · Case mgmt ${money(p.split.case_management)} · Savings ${money(p.split.savings)} · Cash in Hand ${money(p.split.checking)}${p.legacy?.breakdown?.paid_to_loan ? ` · Loan ${money(p.legacy.breakdown.paid_to_loan)}` : ""}${p.status === "flagged" ? ` · ${p.notes}` : ""}${p.source_info ? ` · Source: ${p.source_info.label}` : ""}`} />
        )) : <Empty>No paychecks.</Empty>}
      </Section>
      <Section title={`Savings requests · ${d.requests.length}`} testId="financial-savings-requests">
        {d.requests.length ? d.requests.map((r) => (
          <Line key={r.id} testId={`financial-savings-request-${r.id}`} right={money(r.amount)}
            main={`${words(r.request_type)} · ${r.status}`} sub={`${r.reason} · requested ${fmt(r.requested_at)} · reviewed ${fmt(r.reviewed_at)} by ${r.reviewed_by?.name || "—"}`} />
        )) : <Empty>No savings requests.</Empty>}
      </Section>
      <Section title={`Expenses logged in Life Pass · ${money(d.expenses.this_month_total || 0)} this month`} testId="financial-app-expenses">
        {d.expenses.expenses.length ? (
          <Collapsible label={`${d.expenses.expenses.length} expenses`} testId="financial-app-expenses">
            {d.expenses.expenses.map((x) => (
              <Line key={x.id} testId={`financial-app-expense-${x.id}`} right={money(x.amount)} main={`${words(x.category)} · ${fmt(`${x.spent_on}T12:00:00`)}`} sub={x.note || "—"} />
            ))}
          </Collapsible>
        ) : <Empty>No expenses logged in the app.</Empty>}
      </Section>
      <Section title="Ledger" testId="financial-ledger">
        {rows.length ? (
          <Collapsible label={rows.length < (d.ledger.total || 0) ? `Latest ${rows.length} of ${d.ledger.total} entries` : `${rows.length} entries`} testId="financial-ledger">
            {rows.map((t) => (
              <Line key={t.id} testId={`financial-ledger-row-${t.id}`} right={`${t.direction === "debit" ? "−" : "+"}${money(t.amount)}`}
                main={`${words(t.bucket)} · ${words(t.type)}`} sub={`${fmt(t.created_at)} · balance after ${money(t.balance_after ?? 0)}${t.description ? ` · ${t.description}` : ""}`} />
            ))}
          </Collapsible>
        ) : <Empty>No ledger entries.</Empty>}
      </Section>
      <Section title="Staff session payouts · old platform history" testId="financial-legacy-payouts">
        {payouts.length ? (
          <Collapsible label={`${payouts.length} records · ${money(payouts.reduce((a, p) => a + (p.amount || 0), 0))} · history only, not payable`} testId="financial-legacy-payouts">
            {payouts.map((p) => (
              <Line key={p.id} testId={`financial-legacy-payout-${p.id}`} right={money(p.amount)}
                main={`${words(p.source)} · ${p.case_manager_name || "—"}`} sub={`${fmt(p.session_date)} · ${p.week_key || ""} · was ${p.legacy_status}${p.amount_resident ? ` · resident share ${money(p.amount_resident)}` : ""}`} />
            ))}
          </Collapsible>
        ) : <Empty>None.</Empty>}
      </Section>
    </div>
  );
}
