import React, { useEffect, useState } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, ChevronDown, ChevronLeft, ChevronRight, FileBarChart, PiggyBank, Wallet, TrendingDown, TrendingUp, Landmark } from "lucide-react";
import { finApi, finPref, money } from "@/lib/financeApi";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { monthLabel } from "@/components/nds/windows/finance/flow/TxnCard";
import { CategoryList } from "@/components/nds/windows/finance/flow/CategoryList";
import { TxnDetail } from "@/components/nds/windows/finance/flow/TxnDetail";
import { AttentionList } from "@/components/nds/windows/finance/flow/AttentionList";
import { PullReport } from "@/components/nds/windows/finance/flow/PullReport";
import { StatementTile } from "@/components/nds/windows/finance/flow/StatementTile";
import { DuesCard, DuesResident, DuesView } from "@/components/nds/windows/finance/flow/Dues";
import ArrangeBoard from "@/components/nds/ArrangeBoard";
import { ServiceCard } from "@/components/nds/windows/finance/flow/ServiceCard";
import { StatementCard, StatementList } from "@/components/nds/windows/finance/flow/StatementList";
import { StatementReview } from "@/components/nds/windows/finance/flow/StatementReview";
import { DuesCheck } from "@/components/nds/windows/finance/flow/DuesCheck";
import { PortalCard, PortalList, PortalReview } from "@/components/nds/windows/finance/flow/PortalCheck";
import { InternalCard } from "@/components/nds/windows/finance/flow/InternalCard";
import { RecordCheck, WaitingList } from "@/components/nds/windows/finance/flow/VendorChecks";
import { useAllyDetail } from "@/lib/allyContext";
import { SourceCheckButton, SourceCheckPanel } from "@/components/nds/windows/finance/flow/SourceCheck";

const TAB_DEFAULT = { accounts: "rent", fees: "cm" };

function Parts({ parts, total, testid, onPart }) {
  return (
    <div data-testid={`${testid}-parts`} className="pt-2 mt-1 border-t border-white/10 space-y-1.5">
      {parts.map((x) => (
        <button key={x.key} type="button" onClick={() => onPart(x.cat)} data-testid={`${testid}-part-${x.key}`} className="w-full text-left group">
          <div className="flex items-baseline gap-2 text-[11px]"><span className="flex-1 text-nex-silver group-hover:text-nex-gold">{x.label}</span><span className="font-mono text-nex-silver">{money(x.amount)}</span></div>
          <div className="h-1 rounded-full bg-white/5 overflow-hidden"><div className="h-full bg-nex-gold/60" style={{ width: `${total ? Math.max(0, Math.min(100, (x.amount / total) * 100)) : 0}%` }} /></div>
        </button>))}
    </div>
  );
}

function PaidBy({ rows, per }) {
  return (
    <div data-testid="flow-stat-in-paidby" className="pt-2 mt-1 border-t border-white/10 space-y-1.5">
      <div className="nds-label-dim text-[9px]">Rent & PACT Fee paid {per === "all time" ? "in all time" : `this ${per}`} by</div>
      {rows.map((x) => (
        <div key={x.key} data-testid={`flow-stat-in-paidby-${x.key}`} className="text-[11px]">
          <div className="flex items-baseline gap-2"><span className="flex-1 text-nex-silver">{x.label}</span><span className="font-mono text-nex-silver">{money(x.rent + x.cm)}</span></div>
          <div className="text-[10px] text-nex-muted">Rent {money(x.rent)} · case mgmt {money(x.cm)}{x.rent_pending + x.cm_pending > 0 ? ` · + ${money(x.rent_pending + x.cm_pending)} awaiting employer` : ""}</div>
        </div>))}
      {!rows.length && <div className="text-[11px] text-nex-muted">Nothing paid toward rent or case management this {per}.</div>}
    </div>
  );
}

function Stat({ label, value, prev, display, hint, Icon, tone, testid, per, parts, partsLabel, onPart, extra }) {
  const diff = value - prev;
  const [open, setOpen] = useState(false);
  return (
    <div data-testid={testid} className="p-4 rounded-md border border-white/10 bg-white/[0.03] space-y-1">
      <div className="flex items-center gap-2 nds-label-dim text-[9px]"><Icon className={`h-3.5 w-3.5 ${tone}`} />{label}</div>
      <div className={`font-mono text-xl sm:text-2xl tabular-nums ${tone}`} data-testid={`${testid}-value`}>{display ?? money(value)}</div>
      {prev != null && <div className="text-[11px] text-nex-muted">{diff === 0 ? `Same as last ${per}` : `${diff > 0 ? "▲" : "▼"} ${money(Math.abs(diff))} vs last ${per}`}</div>}
      <div className="text-[10px] text-nex-muted/70 leading-snug">{hint}</div>
      {(parts?.length > 0 || extra) && <button type="button" onClick={() => setOpen((o) => !o)} data-testid={`${testid}-toggle`} className="inline-flex items-center gap-1 text-[11px] text-nex-gold hover:underline pt-1">
        {partsLabel}<ChevronDown className={`h-3 w-3 transition-transform ${open ? "rotate-180" : ""}`} /></button>}
      {open && parts?.length > 0 && <Parts parts={parts} total={value} testid={testid} onPart={onPart} />}
      {open && extra}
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

const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${money(Math.abs(v))}`;

function Home({ d, go, params }) {
  const s = d.summary;
  const all = d.kind === "all";
  const p = all ? {} : d.previous;
  const per = all ? "all time" : d.kind;
  const ch = all ? "all time" : `change this ${d.kind}`;
  const [dues] = useLoad(() => finApi.get("/flow/dues", params), [JSON.stringify(params)]);
  const pick = (k) => <div data-testid={`flow-${k}-pick-period`} className="p-4 rounded-md border border-white/10 bg-white/[0.02] text-sm text-nex-muted">
    <span className="text-nex-silver font-semibold">{k === "statements" ? "Monthly statement check" : "Employer invoice report check"}</span> · Pick a week or month to run this check</div>;
  return (
    <div className="space-y-6" data-testid="flow-home">
      {d.statement && !all && <div data-testid="flow-statement-badge" className="text-xs text-emerald-200 px-3 py-2 rounded-md border border-emerald-400/30 bg-emerald-500/[0.05]">Built from the {d.statement.month} statement PDF — real cash only. Staff hours and tracking lines sit under Internal moves.</div>}
      <div className="grid gap-3 grid-cols-2 xl:grid-cols-4">
        <Stat per={per} testid="flow-stat-in" label="Money in" value={s.in} prev={p.in} parts={s.in_parts} partsLabel="Where it came from" extra={<>
          <button type="button" onClick={() => go({ v: "waiting" })} data-testid="flow-waiting-line" className="block text-left text-[11px] text-amber-200 hover:underline">Waiting on vendor payment {money(d.waiting?.amount || 0)} · {d.waiting?.count || 0} paycheck{d.waiting?.count === 1 ? "" : "s"}</button>
          {dues.data && <PaidBy rows={dues.data.period.paid_by} per={per} />}</>} onPart={(k) => go({ v: "cat", cat: d.categories.find((c) => c.key === k) })} Icon={TrendingUp} tone="text-emerald-300" hint="Actual cash received · employer payments for resident labor" />
        <Stat per={per} testid="flow-stat-out" label="Money out" value={s.out} prev={p.out} parts={s.out_parts} partsLabel="Where it went" onPart={(k) => go({ v: "cat", cat: d.categories.find((c) => c.key === k) })} Icon={TrendingDown} tone="text-red-300" hint="Actual cash paid out · resident payouts, landlord checks and program spending (staff hours are tracked, not paid)" />
        <Stat per={per} testid="flow-stat-held" label={`Held for residents · ${ch}`} value={s.held - (p.held || 0)} display={signed(s.held - (p.held || 0))} Icon={PiggyBank} tone="text-nex-gold" hint={`Running total ${money(s.held)} at the end of the ${all ? "range" : d.kind} · savings ${money(s.held_by_bucket.savings)} · cash ${money(s.held_by_bucket.checking)} · rent ${money(s.held_by_bucket.escrow)}`} />
        <Stat per={per} testid="flow-stat-loans" label={`Line of credit · ${ch}`} value={s.loans_out - (p.loans_out || 0)} display={signed(s.loans_out - (p.loans_out || 0))} Icon={Landmark} tone="text-sky-300" hint={`Running total ${money(s.loans_out)} still owed at the end of the ${all ? "range" : d.kind}`} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => go({ v: "vendor_check" })} data-testid="flow-record-vendor-check" className="px-3 py-1.5 rounded-sm border border-nex-gold/50 text-nex-gold text-xs hover:bg-nex-gold/10">Record vendor check</button>
        {(d.waiting?.count || 0) > 0 && <span className="text-[11px] text-nex-muted" data-testid="flow-waiting-note">Money in counts paychecks once their vendor check is recorded, so headline numbers may differ from the statement until then. {money(d.waiting.amount)} is expected, not yet received.</span>}
      </div>
      <InternalCard items={d.internal} total={s.internal} prev={all ? null : p.internal} per={per} note="Rent withheld and case management lines include pay still waiting on vendor." />
      <div data-testid="flow-residents-active" title="Archived residents are not counted. Money in and out still include their history."
        className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3 rounded-md border border-white/10 bg-white/[0.02]">
        <span className="nds-label-dim text-[10px]">Residents w/ activity</span>
        <span className="font-mono text-xl text-nex-silver" data-testid="flow-residents-active-value">{(d.residents_active ?? 0).toLocaleString()}</span>
        <span className="text-[11px] text-nex-muted">Active residents only · {all ? "All time" : `${d.date_from} to ${d.date_to}`}. Archived residents are not counted. Money in and out still include their history.</span>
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
          <div className="flex-1"><div className="text-nex-silver font-semibold">Pull a report</div><div className="text-xs text-nex-muted">One resident, staff payroll, a category, a week or a month, as PDF or spreadsheet</div></div>
          <ArrowRight className="h-4 w-4 text-nex-gold" />
        </button>
        <StatementTile d={d} params={params} />
      </div>
      <ArrangeBoard board="finance_report" label="report cards" gridClass="grid-cols-1" ids={["dues", "statements", "portal", "service"]} labels={{ dues: "Rent & case management", statements: "Monthly statement check", portal: "Employer invoice report check", service: "Subsidized Service Delivery" }} renderTile={(id) => ({
        dues: <DuesCard s={dues} onOpen={() => go({ v: "dues" })} />,
        statements: all ? pick("statements") : <StatementCard onOpen={() => go({ v: "statements" })} />,
        portal: all ? pick("portal") : <PortalCard onOpen={() => go({ v: "portal" })} />,
        service: <ServiceCard params={params} per={per} />,
      }[id])} />
      <section className="space-y-3">
        <h3 className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold">Where the money moved · tap a card to see every entry</h3>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{d.categories.map((c) => <CatCard key={c.key} c={c} onOpen={() => go({ v: "cat", cat: c })} />)}</div>
      </section>
    </div>
  );
}

const weekLabel = (w) => `Week ending ${new Date(`${w}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}`;

function PeriodBar({ mode, setMode, items, value, setValue }) {
  const i = items.indexOf(value);
  const label = mode === "week" ? weekLabel : monthLabel;
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="flow-month-bar">
      <div className="flex rounded-sm border border-white/10 overflow-hidden" role="tablist">{[["month", "Month"], ["week", "Week"], ["all", "All time"]].map(([k, l]) => (
        <button key={k} type="button" role="tab" aria-selected={mode === k} onClick={() => setMode(k)} data-testid={`flow-mode-${k}`}
          className={`px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.16em] ${mode === k ? "bg-nex-gold/15 text-nex-gold" : "text-nex-muted hover:text-nex-silver"}`}>{l}</button>))}</div>
      {mode === "all" ? <span data-testid="flow-all-label" className="text-base sm:text-xl font-semibold text-nex-silver">All time</span> : <>
      <button type="button" disabled={i <= 0} onClick={() => setValue(items[i - 1])} data-testid="flow-month-prev" aria-label="Previous" className="p-2 rounded-sm border border-white/10 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
      <select value={value} onChange={(e) => setValue(e.target.value)} data-testid="flow-month-select" className="bg-transparent text-base sm:text-xl font-semibold text-nex-silver outline-none cursor-pointer [color-scheme:dark] max-w-[19rem]">
        {[...items].reverse().map((m) => <option key={m} value={m} className="bg-black text-base">{label(m)}</option>)}</select>
      <button type="button" disabled={i >= items.length - 1} onClick={() => setValue(items[i + 1])} data-testid="flow-month-next" aria-label="Next" className="p-2 rounded-sm border border-white/10 text-nex-muted hover:text-nex-gold disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
      </>}
    </div>
  );
}

const TITLE = { waiting: "Waiting on vendor payment", vendor_check: "Record vendor check", attention: "Needs attention", report: "Pull a report", txn: "Entry detail", dues: "Rent & case management", statements: "Monthly statement check", statement: "Statement review", dues_check: "Rent & case mgmt vs PDF", portal: "Employer invoice report check", portal_review: "Invoice report review" };

/** Desk tiles open the report with their trailing range: show that range's totals on top (same helper as the desk). */
function RangeStrip({ range, onClear }) {
  const [r] = useLoad(() => finApi.get("/flow", range), [range.start, range.end]);
  const s = r.data?.summary;
  return (
    <div data-testid="flow-range-strip" className="mx-5 mt-3 px-3 py-2 border border-nex-gold/40 bg-nex-gold/5 rounded-sm flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px]">
      <span className="font-mono uppercase tracking-[0.16em] text-nex-gold">Last 30 days · {range.start} → {range.end}</span>
      {s ? <>
        <span data-testid="flow-range-in">Money in <b className="font-mono">{money(s.in)}</b></span>
        <span data-testid="flow-range-out">Money out <b className="font-mono">{money(s.out)}</b></span>
        <span data-testid="flow-range-internal" className="text-nex-muted">Internal {money(s.internal)}</span>
        <span className="text-nex-muted">· matches the desk tiles · cards below show the picked month/week</span>
      </> : <span className="text-nex-muted">{r.error ? "Couldn't load this range" : "Loading…"}</span>}
      <button type="button" onClick={onClear} data-testid="flow-range-clear" className="ml-auto font-mono uppercase tracking-[0.16em] text-nex-muted hover:text-nex-gold">Hide</button>
    </div>
  );
}

/** Finance Report — one month or week at a time, as cards: in / out / held, categories, needs attention, fixes, reports. */
export default function FinFlowContent({ win }) {
  const p = win?.payload || {};
  const [range, setRange] = useState(p.start && p.end ? { start: p.start, end: p.end } : null);
  const isSuper = useIsSuper();
  const [ms] = useLoad(() => (isSuper ? finApi.get("/flow/months") : Promise.resolve(null)), [isSuper]);
  const [mode, setModeRaw] = useState(() => (p.week ? "week" : p.month === "all" ? "all" : p.month ? "month" : finPref.get("flow_mode", "month")));
  const [picked, setPicked] = useState(() => p.week || (p.month !== "all" && p.month) || finPref.get(`flow_${finPref.get("flow_mode", "month")}`, ""));
  const items = mode === "all" ? ["all"] : (mode === "week" ? ms.data?.weeks : ms.data?.months) || [];
  const value = items.includes(picked) ? picked : items[items.length - 1];
  const params = value ? { [mode === "all" ? "month" : mode]: value } : null;
  const pkey = `${mode}:${value}`;
  const [stack, setStack] = useState(() => (p.view ? [{ v: p.view }] : p.cat ? [{ v: "cat", cat: { key: p.cat, label: p.catLabel } }] : []));
  useEffect(() => {  // re-opened from the desk on another period: move this window there
    if (!p.nonce) return;
    const m = p.week ? "week" : p.month === "all" ? "all" : /^\d{4}-\d{2}$/.test(p.month || "") ? "month" : "week";
    setModeRaw(m);
    setPicked(p.week || (p.month !== "all" && p.month) || "");
    setStack(p.view ? [{ v: p.view }] : p.cat ? [{ v: "cat", cat: { key: p.cat, label: p.catLabel } }] : []);
  }, [p.nonce]); // eslint-disable-line react-hooks/exhaustive-deps
  const [nonce, setNonce] = useState(0);
  const [catPart, setCatPart] = useState({});
  const [check, setCheck] = useState(null);
  const [ov, reload] = useLoad(() => (params ? finApi.get("/flow", params) : Promise.resolve(null)), [pkey, nonce]);
  const topV = stack[stack.length - 1];
  useAllyDetail(win?.id, { step: topV ? (topV.v === "cat" ? topV.cat?.label : TITLE[topV.v] || topV.v) : `${mode === "week" ? "Week" : mode === "all" ? "All time" : "Month"} view` });
  if (!isSuper) return <Empty testid="flow-forbidden">Only a Super Admin can view the finance report.</Empty>;
  if (ms.error) return <ErrorBox testid="flow-error" error={ms.error} />;
  if (ov.error) return <ErrorBox testid="flow-error" error={ov.error} onRetry={reload} />;
  if (!value || !ov.data) return <Loading testid="flow-loading" label={`Building the ${mode}…`} />;
  const keep = (st) => (["cat", "dues", "dues_res", "dues_check", "report", "attention", "statements", "statement", "portal", "portal_review"].includes(st[st.length - 1]?.v) ? st : []);
  const setValue = (m) => { finPref.set(`flow_${mode}`, m); setPicked(m); setStack(keep); };
  const setMode = (m) => { finPref.set("flow_mode", m); setModeRaw(m); setPicked(finPref.get(`flow_${m}`, "")); setStack((st) => keep(m !== "month" ? st.filter((x) => x.v !== "dues_check") : st)); };
  const go = (v) => setStack((s) => [...s, v]);
  const top = stack[stack.length - 1];
  const openTxn = (id) => go({ v: "txn", id });
  const changed = () => setNonce((n) => n + 1);
  const tabKey = top?.v === "cat" && TAB_DEFAULT[top.cat.key] ? catPart[top.cat.key] || TAB_DEFAULT[top.cat.key] : null;
  const checkKey = tabKey && `${pkey}:${tabKey}`;
  return (
    <div data-testid="flow-content" className="flex flex-col h-full">
      <div className="px-5 py-3 border-b border-white/10 flex flex-wrap items-center gap-3">
        {top ? <button type="button" onClick={() => setStack((s) => s.slice(0, -1))} data-testid="flow-back" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold"><ArrowLeft className="h-3.5 w-3.5" /> Back</button>
          : <Wallet className="h-4 w-4 text-nex-gold" />}
        {top && <span className="text-nex-silver font-semibold" data-testid="flow-view-title">{top.v === "cat" ? (top.cat.label || ov.data.categories.find((c) => c.key === top.cat.key)?.label) : top.v === "dues_res" ? top.name : TITLE[top.v]}</span>}
        {!["statement", "portal_review"].includes(top?.v) && <div className="ml-auto flex flex-wrap items-center gap-2">
          {tabKey && <SourceCheckButton onRun={() => setCheck({ key: checkKey, n: Date.now() })} />}
          <PeriodBar mode={mode} setMode={setMode} items={items} value={value} setValue={setValue} /></div>}
      </div>
      {range && !top && <RangeStrip range={range} onClear={() => setRange(null)} />}
      <div className={`flex-1 overflow-y-auto p-5 transition-opacity ${ov.loading ? "opacity-40 pointer-events-none" : ""}`} aria-busy={ov.loading} data-testid="flow-body">
        {!top && <Home d={ov.data} go={go} params={params} />}
        {top?.v === "dues" && <DuesView key={pkey} params={params} onResident={(x) => go({ v: "dues_res", id: x.id, name: x.name })} onCheck={mode === "month" ? () => go({ v: "dues_check" }) : null} />}
        {top?.v === "dues_check" && <DuesCheck key={pkey} month={mode === "month" ? value : value.slice(0, 7)} />}
        {top?.v === "dues_res" && <DuesResident key={pkey} rid={top.id} params={params} />}
        {top?.v === "portal" && <PortalList from={ov.data.date_from} to={ov.data.date_to} onOpen={(x) => go({ v: "portal_review", id: x.id })} />}
        {top?.v === "portal_review" && <PortalReview id={top.id} />}
        {top?.v === "statements" && <StatementList from={ov.data.date_from} to={ov.data.date_to} onOpen={(x) => go({ v: "statement", id: x.id })} />}
        {top?.v === "statement" && <StatementReview key={top.id} id={top.id} onReplaced={(nid) => setStack((st) => [...st.slice(0, -1), { v: "statement", id: nid }])} onDeleted={() => setStack((st) => st.slice(0, -1))} />}
        {tabKey && check?.key === checkKey && <SourceCheckPanel key={check.n} tab={tabKey} params={params} onClose={() => setCheck(null)} />}
        {top?.v === "cat" && <CategoryList key={`${pkey}:${nonce}`} cat={ov.data.categories.find((c) => c.key === top.cat.key) || top.cat} params={params} onOpen={openTxn}
          {...(TAB_DEFAULT[top.cat.key] ? { part: tabKey, onPart: (k) => setCatPart((s) => ({ ...s, [top.cat.key]: k })) } : {})} />}
        {top?.v === "txn" && <TxnDetail id={top.id} onOpen={openTxn} onChanged={changed} />}
        {top?.v === "waiting" && <WaitingList />}
        {top?.v === "vendor_check" && <RecordCheck isSuper={isSuper} onDone={changed} />}
        {top?.v === "attention" && <AttentionList key={`${pkey}:${nonce}`} params={params} onOpen={openTxn} onChanged={changed} />}
        {top?.v === "report" && <PullReport key={pkey} from={ov.data.date_from} to={ov.data.date_to} categories={ov.data.categories} />}
      </div>
    </div>
  );
}
