import React, { useState } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, FileBarChart, PiggyBank, Wallet, TrendingDown, TrendingUp, Landmark } from "lucide-react";
import { finApi, finPref, money } from "@/lib/financeApi";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { monthLabel } from "@/components/nds/windows/finance/flow/TxnCard";
import { CategoryList } from "@/components/nds/windows/finance/flow/CategoryList";
import { TxnDetail } from "@/components/nds/windows/finance/flow/TxnDetail";
import { AttentionList } from "@/components/nds/windows/finance/flow/AttentionList";
import { PullReport } from "@/components/nds/windows/finance/flow/PullReport";
import { DuesCard, DuesResident, DuesView } from "@/components/nds/windows/finance/flow/Dues";

function Stat({ label, value, prev, hint, Icon, tone, testid }) {
  const diff = value - prev;
  return (
    <div data-testid={testid} className="p-4 rounded-md border border-white/10 bg-white/[0.03] space-y-1">
      <div className="flex items-center gap-2 nds-label-dim text-[9px]"><Icon className={`h-3.5 w-3.5 ${tone}`} />{label}</div>
      <div className={`font-mono text-xl sm:text-2xl tabular-nums ${tone}`}>{money(value)}</div>
      <div className="text-[11px] text-nex-muted">{diff === 0 ? "Same as last month" : `${diff > 0 ? "▲" : "▼"} ${money(Math.abs(diff))} vs last month`}</div>
      <div className="text-[10px] text-nex-muted/70 leading-snug">{hint}</div>
    </div>
  );
}

function CatCard({ c, onOpen }) {
  return (
    <button type="button" onClick={onOpen} data-testid={`flow-cat-${c.key}`} disabled={!c.count}
      className="group text-left p-4 rounded-md border border-white/10 bg-white/[0.02] hover:border-nex-gold/50 hover:bg-nex-gold/[0.04] disabled:opacity-40 disabled:hover:border-white/10 transition-colors space-y-3">
      <div className="flex items-center gap-2"><span className="text-nex-silver font-semibold flex-1">{c.label}</span><span className="font-mono text-[10px] text-nex-muted">{c.count} entries</span><ArrowRight className="h-3.5 w-3.5 text-nex-muted group-hover:text-nex-gold" /></div>
      <div className="grid grid-cols-2 gap-2 text-sm">
        <div><div className="nds-label-dim text-[9px]">{c.in_label}</div><div className="font-mono text-emerald-300">{money(c.in)}</div></div>
        <div><div className="nds-label-dim text-[9px]">{c.out_label}</div><div className="font-mono text-red-300">{money(c.out)}</div></div>
      </div>
      <div className="text-[11px] text-nex-muted">{c.hint}</div>
    </button>
  );
}

function Home({ d, go, month }) {
  const s = d.summary;
  const p = d.previous;
  return (
    <div className="space-y-6" data-testid="flow-home">
      <div className="grid gap-3 grid-cols-2 xl:grid-cols-4">
        <Stat testid="flow-stat-in" label="Money in" value={s.in} prev={p.in} Icon={TrendingUp} tone="text-emerald-300" hint="Paychecks earned, deposits and loan repayments" />
        <Stat testid="flow-stat-out" label="Money out" value={s.out} prev={p.out} Icon={TrendingDown} tone="text-red-300" hint="Loans given, savings withdrawn, cash and payouts" />
        <Stat testid="flow-stat-held" label="Held for residents" value={s.held} prev={p.held} Icon={PiggyBank} tone="text-nex-gold" hint={`Month-end savings ${money(s.held_by_bucket.savings)} · cash ${money(s.held_by_bucket.checking)} · rent ${money(s.held_by_bucket.escrow)}`} />
        <Stat testid="flow-stat-loans" label="Loans outstanding" value={s.loans_out} prev={p.loans_out} Icon={Landmark} tone="text-sky-300" hint="What residents still owe on loans at month end" />
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <button type="button" onClick={() => go({ v: "attention" })} data-testid="flow-open-attention"
          className={`text-left p-5 rounded-md border transition-colors flex items-center gap-4 ${d.attention ? "border-orange-400/40 bg-orange-500/[0.06] hover:bg-orange-500/10" : "border-emerald-400/30 bg-emerald-500/[0.05]"}`}>
          <AlertTriangle className={`h-6 w-6 ${d.attention ? "text-orange-300" : "text-emerald-300"}`} />
          <div className="flex-1"><div className="text-nex-silver font-semibold">Needs attention</div><div className="text-xs text-nex-muted">Duplicates, splits, negative balances, archived residents, mismatches, overdue</div></div>
          <span data-testid="flow-attention-count" className="font-mono text-2xl text-orange-200">{d.attention}</span>
        </button>
        <button type="button" onClick={() => go({ v: "report" })} data-testid="flow-open-report" className="text-left p-5 rounded-md border border-nex-gold/30 bg-nex-gold/[0.04] hover:bg-nex-gold/10 transition-colors flex items-center gap-4">
          <FileBarChart className="h-6 w-6 text-nex-gold" />
          <div className="flex-1"><div className="text-nex-silver font-semibold">Pull a report</div><div className="text-xs text-nex-muted">One resident, staff payroll, a category or the whole month, as PDF or spreadsheet</div></div>
          <ArrowRight className="h-4 w-4 text-nex-gold" />
        </button>
      </div>
      <DuesCard month={month} onOpen={() => go({ v: "dues" })} />
      <section className="space-y-3">
        <h3 className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Where the money moved · tap a card to see every entry</h3>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{d.categories.map((c) => <CatCard key={c.key} c={c} onOpen={() => go({ v: "cat", cat: c })} />)}</div>
      </section>
    </div>
  );
}

function MonthBar({ months, month, setMonth }) {
  const i = months.indexOf(month);
  return (
    <div className="flex items-center gap-2" data-testid="flow-month-bar">
      <button type="button" disabled={i <= 0} onClick={() => setMonth(months[i - 1])} data-testid="flow-month-prev" aria-label="Previous month" className="p-2 rounded-sm border border-white/10 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
      <select value={month} onChange={(e) => setMonth(e.target.value)} data-testid="flow-month-select" className="bg-transparent text-lg sm:text-xl font-semibold text-nex-silver outline-none cursor-pointer [color-scheme:dark]">
        {months.map((m) => <option key={m} value={m} className="bg-black text-base">{monthLabel(m)}</option>)}</select>
      <button type="button" disabled={i >= months.length - 1} onClick={() => setMonth(months[i + 1])} data-testid="flow-month-next" aria-label="Next month" className="p-2 rounded-sm border border-white/10 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
    </div>
  );
}

const TITLE = { attention: "Needs attention", report: "Pull a report", txn: "Entry detail", dues: "Rent & case management" };

/** Finance Report — one month at a time, as cards: in / out / held, categories, needs attention, fixes, reports. */
export default function FinFlowContent() {
  const isSuper = useIsSuper();
  const [ms] = useLoad(() => (isSuper ? finApi.get("/flow/months") : Promise.resolve(null)), [isSuper]);
  const [picked, setPicked] = useState(() => finPref.get("flow_month", ""));
  const months = ms.data?.months || [];
  const month = months.includes(picked) ? picked : months[months.length - 1];
  const [stack, setStack] = useState([]);
  const [nonce, setNonce] = useState(0);
  const [ov, reload] = useLoad(() => (month ? finApi.get("/flow", { month }) : Promise.resolve(null)), [month, nonce]);
  if (!isSuper) return <Empty testid="flow-forbidden">Only a Super Admin can view the finance report.</Empty>;
  if (ms.error) return <ErrorBox testid="flow-error" error={ms.error} />;
  if (ov.error) return <ErrorBox testid="flow-error" error={ov.error} onRetry={reload} />;
  if (!month || !ov.data) return <Loading testid="flow-loading" label="Building the month…" />;
  const setMonth = (m) => { finPref.set("flow_month", m); setPicked(m); setStack((st) => (["dues", "dues_res", "report"].includes(st[st.length - 1]?.v) ? st : [])); };
  const go = (v) => setStack((s) => [...s, v]);
  const top = stack[stack.length - 1];
  const openTxn = (id) => go({ v: "txn", id });
  const changed = () => setNonce((n) => n + 1);
  return (
    <div data-testid="flow-content" className="flex flex-col h-full">
      <div className="px-5 py-3 border-b border-white/10 flex flex-wrap items-center gap-3">
        {top ? <button type="button" onClick={() => setStack((s) => s.slice(0, -1))} data-testid="flow-back" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold"><ArrowLeft className="h-3.5 w-3.5" /> Back</button>
          : <Wallet className="h-4 w-4 text-nex-gold" />}
        {top && <span className="text-nex-silver font-semibold" data-testid="flow-view-title">{top.v === "cat" ? top.cat.label : top.v === "dues_res" ? top.name : TITLE[top.v]}</span>}
        <div className="ml-auto"><MonthBar months={months} month={month} setMonth={setMonth} /></div>
      </div>
      <div className="flex-1 overflow-y-auto p-5">
        {!top && <Home d={ov.data} go={go} month={month} />}
        {top?.v === "dues" && <DuesView month={month} onResident={(x) => go({ v: "dues_res", id: x.id, name: x.name })} />}
        {top?.v === "dues_res" && <DuesResident rid={top.id} />}
        {top?.v === "cat" && <CategoryList key={nonce} cat={ov.data.categories.find((c) => c.key === top.cat.key) || top.cat} month={month} onOpen={openTxn} />}
        {top?.v === "txn" && <TxnDetail id={top.id} onOpen={openTxn} onChanged={changed} />}
        {top?.v === "attention" && <AttentionList key={nonce} month={month} onOpen={openTxn} onChanged={changed} />}
        {top?.v === "report" && <PullReport from={ov.data.date_from} to={ov.data.date_to} categories={ov.data.categories} />}
      </div>
    </div>
  );
}
