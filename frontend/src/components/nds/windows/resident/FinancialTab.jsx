import React, { useEffect, useState } from "react";
import axios from "axios";
import { finApi, money } from "@/lib/financeApi";
import { PaycheckRow } from "@/components/nds/windows/finance/PaychecksTab";
import { ArchiveViewChips } from "@/components/nds/ArchiveView";
import { BulkArchiveBar } from "@/components/nds/BulkArchiveBar";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { HowToFix } from "@/components/nds/HowToFix";
import { reApi } from "@/lib/residentApi";
import { BulkBar, RowTools } from "@/components/nds/windows/resident/RowTools";
import { usePhone } from "@/lib/compactLayout";
import { PhoneSections } from "@/components/nds/SubScreen";

const Tools = ({ on, kind, row, onChanged, children, sel }) => (on
  ? <RowTools kind={kind} row={row} onChanged={onChanged} checked={sel?.[kind]?.includes(row.id)} onCheck={sel?.toggle(kind)}>{children}</RowTools> : children);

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

const Collapsible = ({ label, testId, children, defaultOpen = false }) => {
  const [open, setOpen] = useState(defaultOpen);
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
    <HowToFix code="gross_gap" testid="fix-gross-gap" details={`gap ${s.gross_gap}; live ${JSON.stringify(s.live_paychecks)}; old ${JSON.stringify(s.old_portal)}`} />
  </div>
);

/** Resident paychecks: Active / Archived / All, edit in place, group archive / unarchive, SA permanent delete. */
function PaycheckList({ resident, onMoney, hideId }) {
  const [view, setView] = useState("active");
  const [rows, setRows] = useState(null);
  const [sel, setSel] = useState([]);
  const [arch, setArch] = useState(null);
  const isSuper = useIsSuper();
  const load = () => finApi.get("/paychecks", { resident_id: resident.id, view }).then((p) => { setRows(p.paychecks); setSel([]); }).catch(() => setRows([]));
  useEffect(() => { load(); }, [resident.id, view]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reApi.get("/residents/archive/reasons").then(setArch).catch(() => {}); }, []);
  const changed = () => { load(); onMoney(); window.dispatchEvent(new CustomEvent("fin:paycheck-logged")); };
  const can = arch?.can_archive;
  const list = (rows || []).filter((p) => p.id !== hideId);
  const allOn = list.length > 0 && list.every((p) => sel.includes(p.id));
  return (
    <Section title={`Paychecks · ${list.length}`} testId="financial-paychecks">
      <div className="flex flex-wrap items-center gap-3">
        <ArchiveViewChips prefix="financial-paychecks" view={view} setView={setView} size="sm" />
        {can && list.length > 0 && (
          <label className="inline-flex items-center gap-1.5 font-mono text-[9px] tracking-[0.18em] uppercase text-nex-muted">
            <input type="checkbox" checked={allOn} onChange={() => setSel(allOn ? [] : list.map((p) => p.id))} data-testid="financial-paychecks-select-all" /> Select all
          </label>
        )}
      </div>
      {can && <BulkArchiveBar kind="paychecks" label="paychecks" selected={sel} selectedArchived={list.filter((p) => p.archived).map((p) => p.id)}
        canDelete={isSuper} onDone={changed} testid="financial-paychecks-bulk" />}
      {!rows ? <Empty>Loading…</Empty> : list.length ? (
        <ul>
          {list.map((p) => (
            <div key={p.id} data-testid={`financial-paycheck-${p.id}`} className="flex items-start gap-2">
              {can && <input type="checkbox" className="mt-4" checked={sel.includes(p.id)} onChange={() => setSel((s) => (s.includes(p.id) ? s.filter((x) => x !== p.id) : [...s, p.id]))}
                data-testid={`financial-paycheck-check-${p.id}`} aria-label="Select paycheck" />}
              <div className="flex-1 min-w-0">
                {p.archived && <span data-testid={`financial-paycheck-archived-${p.id}`} className="inline-block mt-2 px-2 py-0.5 rounded-full border border-amber-400/40 text-amber-300 font-mono text-[8px] tracking-[0.18em] uppercase">Archived · not in balances</span>}
                <PaycheckRow pc={p} inCampus onChanged={changed} />
              </div>
            </div>
          ))}
        </ul>
      ) : <Empty>{view === "archived" ? "No archived paychecks." : "No paychecks."}</Empty>}
    </Section>
  );
}

export default function FinancialTab({ resident, focus }) {
  const [d, setD] = useState(null);
  const [tick, setTick] = useState(0);
  const sa = useIsSuper();
  const phone = usePhone();
  const [views, setViews] = useState({ ledger: "active", savings: "active", expense: "active" });
  const setView = (k) => (v) => setViews((x) => ({ ...x, [k]: v }));
  const bump = () => setTick((n) => n + 1);
  const [picked, setPicked] = useState({ ledger: [], savings: [], expense: [] });
  const sel = { ...picked, toggle: (k) => (id) => setPicked((p) => ({ ...p, [k]: p[k].includes(id) ? p[k].filter((x) => x !== id) : [...p[k], id] })) };
  const bulk = (k, rows) => sa && <BulkBar kind={k} rows={rows} sel={picked[k]} setSel={(v) => setPicked((p) => ({ ...p, [k]: v }))} onChanged={bump} />;
  useEffect(() => setPicked({ ledger: [], savings: [], expense: [] }), [views, tick]);
  useEffect(() => {
    const rid = resident.id;
    Promise.all([
      finApi.get(`/residents/${rid}/balances`).catch(() => null),
      finApi.get(`/residents/${rid}/ledger`, { page_size: 200, view: views.ledger }).catch(() => null),
      finApi.get("/paychecks", { resident_id: rid }).catch(() => ({ paychecks: [] })),
      finApi.get("/savings/requests", { resident_id: rid, view: views.savings }).catch(() => ({ requests: [] })),
      finApi.get(`/residents/${rid}/legacy`).catch(() => ({})),
      axios.get(`${process.env.REACT_APP_BACKEND_URL}/api/lp/residents/${rid}/financial/expenses`,
        { params: { view: views.expense }, headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } }).then((r) => r.data).catch(() => ({ expenses: [] })),
    ]).then(([b, l, p, s, g, x]) => setD({ balances: b?.balances || {}, ledger: l, paychecks: p.paychecks, requests: s.requests, legacy: g, expenses: x }));
  }, [resident.id, tick, views]);
  if (!d) return <p data-testid="financial-loading" className="text-sm text-nex-muted">Loading…</p>;
  const rows = d.ledger?.items || d.ledger?.rows || d.ledger?.transactions || [];
  const payouts = d.legacy?.session_payouts || [];
  const paychecksNode = <PaycheckList resident={resident} hideId={focus?.paycheckId} onMoney={() => setTick((n) => n + 1)} />;
  const savingsNode = (
      <Section title={`Savings requests · ${d.requests.length}`} testId="financial-savings-requests">
        {sa && <ArchiveViewChips prefix="financial-savings" view={views.savings} setView={setView("savings")} size="sm" />}
        {bulk("savings", d.requests)}
        {d.requests.length ? d.requests.map((r) => (
          <Tools key={r.id} sel={sel} on={sa} kind="savings" row={r} onChanged={bump}><Line testId={`financial-savings-request-${r.id}`} right={money(r.amount)}
            main={`${words(r.request_type)} · ${r.status}`} sub={`${r.reason} · requested ${fmt(r.requested_at)} · reviewed ${fmt(r.reviewed_at)} by ${r.reviewed_by?.name || "—"}`} /></Tools>
        )) : <Empty>No savings requests.</Empty>}
      </Section>);
  const expensesNode = (
      <Section title={`Expenses logged in Life Pass · ${money(d.expenses.this_month_total || 0)} this month`} testId="financial-app-expenses">
        {sa && <ArchiveViewChips prefix="financial-expenses" view={views.expense} setView={setView("expense")} size="sm" />}
        {d.expenses.expenses.length ? (
          <Collapsible defaultOpen={phone} label={`${d.expenses.expenses.length} expenses`} testId="financial-app-expenses">
            {bulk("expense", d.expenses.expenses)}
            {d.expenses.expenses.map((x) => (
              <Tools key={x.id} sel={sel} on={sa} kind="expense" row={x} onChanged={bump}><Line testId={`financial-app-expense-${x.id}`} right={money(x.amount)} main={`${words(x.category)} · ${fmt(`${x.spent_on}T12:00:00`)}`} sub={x.note || "—"} /></Tools>
            ))}
          </Collapsible>
        ) : <Empty>No expenses logged in the app.</Empty>}
      </Section>);
  const ledgerNode = (
      <Section title="Ledger" testId="financial-ledger">
        {sa && <ArchiveViewChips prefix="financial-ledger" view={views.ledger} setView={setView("ledger")} size="sm" />}
        {rows.length ? (
          <Collapsible defaultOpen={phone} label={rows.length < (d.ledger.total || 0) ? `Latest ${rows.length} of ${d.ledger.total} entries` : `${rows.length} entries`} testId="financial-ledger">
            {bulk("ledger", rows)}
            {rows.map((t) => (
              <Tools key={t.id} sel={sel} on={sa} kind="ledger" row={t} onChanged={bump}><Line testId={`financial-ledger-row-${t.id}`} right={`${t.direction === "debit" ? "−" : "+"}${money(t.amount)}`}
                main={`${words(t.bucket)} · ${words(t.type)}`} sub={`${fmt(t.created_at)} · balance after ${money(t.balance_after ?? 0)}${t.description ? ` · ${t.description}` : ""}`} /></Tools>
            ))}
          </Collapsible>
        ) : <Empty>No ledger entries.</Empty>}
      </Section>);
  const payoutsNode = (
      <Section title="Staff session payouts · old platform history" testId="financial-legacy-payouts">
        {payouts.length ? (
          <Collapsible defaultOpen={phone} label={`${payouts.length} records · ${money(payouts.reduce((a, p) => a + (p.amount || 0), 0))} · history only, not payable`} testId="financial-legacy-payouts">
            {payouts.map((p) => (
              <Line key={p.id} testId={`financial-legacy-payout-${p.id}`} right={money(p.amount)}
                main={`${words(p.source)} · ${p.case_manager_name || "—"}`} sub={`${fmt(p.session_date)} · ${p.week_key || ""} · was ${p.legacy_status}${p.amount_resident ? ` · resident share ${money(p.amount_resident)}` : ""}`} />
            ))}
          </Collapsible>
        ) : <Empty>None.</Empty>}
      </Section>);
  const sections = [
    { id: "paychecks", label: "Paychecks", sub: `${d.paychecks.length} on file`, node: paychecksNode },
    { id: "savings", label: "Savings requests", sub: `${d.requests.length} ${views.savings === "active" ? "" : views.savings}`.trim(), node: savingsNode },
    { id: "expenses", label: "Life Pass expenses", sub: `${money(d.expenses.this_month_total || 0)} this month`, node: expensesNode },
    { id: "ledger", label: "Ledger", sub: `${d.ledger?.total ?? rows.length} entries`, node: ledgerNode },
    { id: "payouts", label: "Staff session payouts", sub: `${payouts.length} old platform records`, node: payoutsNode },
  ];
  return (
    <div data-testid="financial-tab" className="space-y-6">
      {sa && <p className="text-[11px] text-nex-muted">Super admins can edit, archive or permanently delete any money line here. Archiving takes it out of balances; unarchiving puts it back.</p>}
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
      {phone ? <PhoneSections testid="financial-phone" sections={sections} /> : <>{paychecksNode}{savingsNode}{expensesNode}{ledgerNode}{payoutsNode}</>}
    </div>
  );
}
