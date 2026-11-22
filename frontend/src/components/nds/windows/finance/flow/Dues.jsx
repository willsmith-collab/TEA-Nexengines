import React, { useState } from "react";
import { GapFix } from "./GapFix";
import { Home, Search, Briefcase, ChevronDown, ChevronUp, FileCheck2, Wallet } from "lucide-react";
import { toast } from "sonner";
import { finApi, money } from "@/lib/financeApi";
import { Chip, Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { day } from "@/components/nds/windows/finance/flow/TxnCard";
import { ReceivePaymentForm } from "@/components/nds/windows/finance/InvoicePayments";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import ResidentMoneyPanel from "@/components/nds/windows/resident/ResidentMoneyPanel";
import StaffLogPaycheck from "@/components/nds/windows/session/StaffLogPaycheck";
import MoveMoney from "@/components/nds/windows/resident/MoveMoney";
import { useAuth } from "@/lib/auth";
import { InvoiceWeek } from "@/components/nds/windows/finance/flow/InvoiceWeek";
import { FixLog, FixWeek } from "@/components/nds/windows/finance/flow/FixWeek";
import { SavingsSlot, StaffMoves, UnlockWeek } from "@/components/nds/windows/finance/flow/LockWeek";
import { UndoSelfLog } from "@/components/nds/windows/finance/flow/UndoSelfLog";
import { LandlordTick } from "@/components/nds/windows/finance/flow/LandlordTick";
import { PlacementPanel } from "@/components/nds/windows/finance/flow/PlacementPanel";
import { CashExplain } from "@/components/nds/windows/finance/flow/CashExplain";
import { EditMoney } from "@/components/nds/windows/finance/flow/WeekEdit";
import { FundingBackfill } from "@/components/nds/windows/finance/flow/FundingBackfill";
import { LedgerDiff } from "@/components/nds/windows/finance/flow/LedgerDiff";

const PanelBtn = ({ onClick, testid, label = "Financial page" }) => (
  <button type="button" onClick={(e) => { e.stopPropagation(); onClick(); }} data-testid={testid}
    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-nex-gold/40 text-nex-gold font-mono text-[10px] uppercase tracking-[0.14em] hover:bg-nex-gold/10 transition-colors">
    <Wallet className="h-3 w-3" />{label}</button>
);

const per = (d) => (d.week ? "this week" : d.month === "all" ? "all time" : "this month");
const Box = ({ label, value, sub, tone = "text-nex-silver", testid }) => (
  <div data-testid={testid} className="p-4 rounded-md border border-white/10 bg-white/[0.03]"><div className="nds-label-dim text-[9px]">{label}</div>
    <div className={`font-mono text-xl tabular-nums ${tone}`}>{value}</div>{sub && <div className="text-[11px] text-nex-muted mt-0.5">{sub}</div>}</div>
);

/** Home card: this period's rent + case management, and how many residents carry a Line of Credit. */
export function DuesCard({ s, onOpen }) {
  const d = s.data;
  return (
    <button type="button" onClick={onOpen} data-testid="flow-open-dues" aria-busy={s.loading} className={`w-full text-left p-5 rounded-md border border-sky-400/30 bg-sky-500/[0.05] hover:bg-sky-500/10 transition-[background-color,opacity] space-y-3 ${s.loading ? "opacity-50" : ""}`}>
      <div className="flex items-center gap-2"><Home className="h-5 w-5 text-sky-300" /><span className="text-nex-silver font-semibold flex-1">Rent & PACT Fee</span>
        {d && <span className="text-xs text-nex-muted" data-testid="flow-dues-card-late">Late {per(d)}: {d.period.rent_late} on rent · {d.period.cm_late} on case mgmt</span>}</div>
      {!d ? <div className="text-xs text-nex-muted">Loading…</div> : (
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4 text-sm">
          <div><div className="nds-label-dim text-[9px]">Rent dues settled · weeks worked {per(d)}</div><div className="font-mono text-sky-200" data-testid="flow-dues-card-rent">{money(d.period.rent_collected)} <span className="text-nex-muted text-xs">of {money(d.month_totals.rent_expected)}</span></div><div className="text-[10px] text-nex-muted" data-testid="flow-dues-card-escrow">Rent escrow received {money(d.period.rent_escrow_received ?? d.period.rent_collected)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Owed to landlord · {per(d)}</div><div className="font-mono text-orange-200" data-testid="flow-dues-card-landlord">{money(d.period.owed_to_landlord)}</div><div className="text-[10px] text-nex-muted">Running total {money(d.to_date.owed_to_landlord)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Case mgmt collected · {per(d)}</div><div className="font-mono text-emerald-300" data-testid="flow-dues-card-cm">{money(d.period.cm_collected)} <span className="text-nex-muted text-xs">of {money(d.month_totals.cm_expected)}</span></div><div className="text-[10px] text-nex-muted">To date {money(d.to_date.cm_collected)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Line of Credit added · {per(d)}</div><div className="font-mono text-amber-200" data-testid="flow-dues-card-loc">{money(d.period.line_of_credit_added)}</div><div className="text-[10px] text-nex-muted">Running total {money(d.line_of_credit)}</div></div>
        </div>)}
    </button>
  );
}

const Credit = ({ amt, wk }) => (amt ? <div className="font-mono text-amber-200">{money(amt)} <span className="text-xs">· {wk} wk</span></div> : <Chip tone="green">Paid up</Chip>);

const Short = ({ due, paid, short }) => (!due ? <Chip tone="grey">Not due</Chip> : short ? <div className="font-mono text-amber-200">{money(short)} short <span className="text-xs text-nex-muted">of {money(due)}</span></div> : <Chip tone="green">Paid {money(paid)}</Chip>);

function ResCard({ x, per: label, onOpen, onPanel }) {
  const p = x.period;
  return (
    <div role="button" tabIndex={0} onClick={() => onOpen(x)} onKeyDown={(e) => e.target === e.currentTarget && (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onOpen(x))} data-testid={`flow-dues-res-${x.id}`} className={`cursor-pointer w-full min-w-0 text-left p-4 rounded-md border transition-colors space-y-2 hover:border-nex-gold/40 ${p.late ? "border-amber-400/30 bg-amber-500/[0.04]" : "border-white/10 bg-white/[0.02]"}`}>
      <div className="flex items-start gap-2"><div className="flex-1 min-w-0"><div className="text-nex-silver font-medium truncate">{x.name}</div><div className="text-[10px] font-mono text-nex-muted">since {day(x.move_in)} · {p.weeks} wk due this {label}</div></div>
        <span data-testid={`flow-dues-res-status-${x.id}`}>{!p.weeks ? <Chip tone="grey">Not due</Chip> : p.late ? <Chip tone="yellow">Late this {label}</Chip> : <Chip tone="green">Up to date</Chip>}</span></div>
      <div className="grid grid-cols-2 gap-2 text-sm">
        <div><div className="nds-label-dim text-[9px] flex items-center gap-1"><Home className="h-3 w-3" />Rent this {label}</div><Short due={p.rent_due} paid={p.rent_paid} short={p.rent_short} /></div>
        <div><div className="nds-label-dim text-[9px] flex items-center gap-1"><Briefcase className="h-3 w-3" />Case mgmt this {label}</div><Short due={p.cm_due} paid={p.cm_paid} short={p.cm_short} /></div>
      </div>
      <div className="text-[11px] text-nex-muted">Line of Credit added this {label} <span className="font-mono text-amber-200" data-testid={`flow-dues-res-added-${x.id}`}>{money(p.added)}</span> · running total <span className="font-mono text-amber-200" data-testid={`flow-dues-res-loc-${x.id}`}>{money(x.line_of_credit)}</span></div>
      <div className="flex justify-end"><PanelBtn onClick={() => onPanel(x)} testid={`flow-dues-res-panel-${x.id}`} label="Pay history & fixes" /></div>
    </div>
  );
}

/** Rent collected from residents minus every check recorded to the landlord; expands to the check list. */
function LandlordBox({ d, p, label }) {
  const [open, setOpen] = useState(false);
  const checks = (d.landlord_checks || []).filter((c) => c.date >= p.date_from && c.date <= p.date_to);
  return (
    <div data-testid="flow-dues-landlord" className={`p-4 rounded-md border border-white/10 bg-white/[0.03] sm:col-span-2 ${open ? "xl:col-span-2" : "xl:col-span-1"}`}>
      <div className="nds-label-dim text-[9px]">Rent owed to landlord · this {label}</div>
      <div className="font-mono text-xl tabular-nums text-orange-200" data-testid="flow-dues-landlord-owed">{money(p.safe_to_write_check ?? Math.max(p.owed_to_landlord, 0))}</div>
      <div className="text-[11px] text-emerald-300 font-semibold" data-testid="flow-dues-safe-check">Safe to write check: {money(p.safe_to_write_check ?? Math.max(p.owed_to_landlord, 0))}</div>
      {p.paid_ahead_of_funds > 0 && <div className="text-[11px] text-red-300" data-testid="flow-dues-paid-ahead">Paid ahead of funds: {money(p.paid_ahead_of_funds)}</div>}
      {p.floating_rent > 0 && <div className="text-[11px] text-amber-200" data-testid="flow-dues-floating-rent">Floating rent, not yet payable: {money(p.floating_rent)} · comes in once employer invoices are paid</div>}
      <div className="text-[11px] text-nex-muted mt-0.5" data-testid="flow-dues-landlord-math">Rent escrow received {money(p.rent_escrow_received ?? p.rent_collected)} − checks to Kingston Hilton {money(p.landlord_paid)}{p.deducted ? ` − costs the landlord reimburses (Wi-Fi etc.) ${money(p.deducted)}` : ""}</div>
      <div className="text-[11px] text-nex-muted" data-testid="flow-dues-landlord-running">Running total since {day(d.since)}: <span className="font-mono text-orange-200">{money(d.owed_to_landlord)}</span>{d.report ? ` · report through ${d.report.range_end}` : ""}</div>
      <button type="button" onClick={() => setOpen(!open)} data-testid="flow-dues-landlord-toggle" className="mt-2 flex items-center gap-1 text-[11px] text-nex-gold hover:underline">
        {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}{open ? "Hide" : "Show"} {checks.length} checks & deductions this {label}</button>
      {open && <div className="mt-2 max-h-64 overflow-y-auto space-y-1" data-testid="flow-dues-landlord-checks">
        {checks.length ? checks.map((c) => (
          <div key={c.id} data-testid={`flow-dues-landlord-check-${c.id}`} className="flex items-start gap-2 text-xs border-t border-white/5 pt-1">
            <span className="font-mono text-nex-muted w-20 shrink-0">{day(c.date)}</span>
            <span className="flex-1 min-w-0 text-nex-muted break-words">{c.legacy && <Chip tone="grey">Old portal</Chip>} {c.deduction && <Chip tone="blue">Deducted</Chip>} {c.from_report && <Chip tone="green">Report</Chip>} {c.notes || "Landlord check"}</span>
            <span className="font-mono text-nex-silver shrink-0">{money(c.amount)}</span></div>)) : <div className="text-xs text-nex-muted">No checks this {label}.</div>}
      </div>}
    </div>
  );
}

/** Who owes what: totals plus every active resident as a card, Line of Credit first. */
export function DuesView({ params, onResident, onCheck }) {
  const [s, load] = useLoad(() => finApi.get("/flow/dues", params), []);
  const per = params.week ? "week" : "month";
  const [q, setQ] = useState("");
  const [only, setOnly] = useState("behind");
  const [panel, setPanel] = useState(null);
  if (s.loading && !s.data) return <Loading testid="flow-dues-loading" />;
  if (s.error) return <ErrorBox testid="flow-dues-error" error={s.error} onRetry={load} />;
  const d = s.data;
  const m = d.month_totals;
  const t = q.trim().toLowerCase();
  const P = d.period;
  const rows = d.residents.filter((x) => (!t || x.name.toLowerCase().includes(t)) && (only === "all" || (only === "behind" ? x.period.late : only === "rent" ? x.period.rent_short > 0 : x.period.cm_short > 0)))
    .sort((a, b) => b.period.added - a.period.added || b.line_of_credit - a.line_of_credit);
  return (
    <div className="space-y-5" data-testid="flow-dues">
      {onCheck && <button type="button" onClick={onCheck} data-testid="flow-dues-open-check" className="w-full text-left p-4 rounded-md border border-nex-gold/30 bg-nex-gold/[0.04] hover:bg-nex-gold/10 transition-colors flex items-center gap-3">
        <FileCheck2 className="h-5 w-5 text-nex-gold" /><div className="flex-1"><div className="text-nex-silver font-semibold">Check against the statement PDF</div><div className="text-xs text-nex-muted">See every entry counted as rent or case management this month, which aren't in the PDF, and archive or delete them</div></div></button>}
      <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 sm:grid-flow-row-dense xl:grid-cols-4">
        <Box testid="flow-dues-rent-month" label={`Rent received this ${per} · real money`} value={money(m.rent_collected)} sub={`+ ${money(m.rent_pending)} awaiting employer (floating) on this ${per}'s paychecks · due ${money(m.rent_expected)} · $175 / week${m.rent_deferred ? ` · ${money(m.rent_deferred)} deferred` : ""}`} tone="text-sky-200" />
        <LandlordBox d={d.to_date} p={P} label={per} />
        <Box testid="flow-dues-cm-month" label={`Case mgmt received this ${per} · available for operations`} value={money(m.cm_collected)} sub={`+ ${money(m.cm_pending)} awaiting employer (floating) on this ${per}'s paychecks · due ${money(m.cm_expected)} · $125 / week${m.cm_deferred ? ` · ${money(m.cm_deferred)} deferred` : ""}`} tone="text-emerald-300" />
        <Box testid="flow-dues-loc-added" label={`Line of Credit added this ${per}`} value={money(P.line_of_credit_added)} sub={`Running total ${money(d.line_of_credit)} · case mgmt collected to date ${money(d.to_date.cm_collected)}`} tone="text-amber-200" />
      </div>
      <FundingBackfill />
      <LedgerDiff />
      <div className="grid gap-3 grid-cols-1 sm:grid-cols-3">
        <Box testid="flow-dues-count-rent" label={`Late on rent this ${per}`} value={`${P.rent_late} of ${P.due}`} sub={`${d.counts.rent_unpaid} carry rent on their Line of Credit overall`} tone="text-amber-200" />
        <Box testid="flow-dues-count-cm" label={`Late on case mgmt this ${per}`} value={`${P.cm_late} of ${P.due}`} sub={`${d.counts.cm_unpaid} carry case mgmt on their Line of Credit overall`} tone="text-amber-200" />
        <Box testid="flow-dues-total-behind" label={`Up to date this ${per}`} value={`${P.due - P.late} of ${P.due}`} sub={`Total Rent & PACT Fee Line of Credit ${money(d.line_of_credit)}`} tone="text-emerald-300" />
      </div>
      <p className="text-xs text-nex-muted">Every week (ending Friday) from move-in until a resident leaves owes $175 rent + $125 PACT Fee — or, when the 35% rule is in effect (gross under $428.57), exactly 35% of gross each, with nothing short. Employer labor invoices pay it on the Friday after the work week — PACT Fee first, then rent — and count as settled once the employer pays (pending until then). A logged paycheck only counts in a week with no invoice. Anything unpaid, plus NCN fees and advances less repayments, is the Line of Credit The Exchange Alliance extends to the resident. Leadership can defer a week's rent or PACT Fee to take it off the total. Everything is as of the end of the period you picked, for residents living in the program then.</p>
      <div className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[200px]"><Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-nex-muted" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search resident" data-testid="flow-dues-search" className={`${field} w-full pl-8`} /></div>
        {[["behind", `Late this ${per}`], ["rent", "Rent late"], ["cm", "Case mgmt late"], ["all", "Everyone"]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setOnly(k)} data-testid={`flow-dues-filter-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${only === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}</button>))}
      </div>
      {!rows.length ? <Empty testid="flow-dues-empty">No residents match.</Empty> : <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">{rows.map((x) => <ResCard key={x.id} x={x} per={per} onOpen={onResident} onPanel={setPanel} />)}</div>}
      <ResidentMoneyPanel rid={panel?.id} name={panel?.name} open={!!panel} onClose={() => { setPanel(null); load(); }} />
    </div>
  );
}

const DeferBox = ({ on, label, busy, onToggle, testid }) => (
  <label data-testid={testid} className={`flex items-center gap-1.5 cursor-pointer select-none text-[11px] ${on ? "text-sky-200" : "text-nex-muted"}`}>
    <input type="checkbox" checked={on} disabled={busy} onChange={onToggle} className="accent-sky-400" data-testid={`${testid}-input`} />Defer {label}
  </label>
);

function InvoicePay({ w, onDone }) {
  const sa = useIsSuper();
  const open = (w.invoices || []).filter((i) => !i.settled && i.can_mark_paid);
  if (!sa || !open.length) return null;
  return <div className="space-y-1.5 pt-1" data-testid={`flow-duesr-invpay-${w.week_ending}`}>{open.map((i) => (
    <div key={i.id} className="text-[11px] text-nex-muted space-y-1"><div>Invoice #{i.number} · whole invoice {money(i.balance_due)} awaiting employer (this resident {money(i.amount)}) · marking it paid settles it for everyone on it</div>
      <ReceivePaymentForm inv={i} onDone={onDone} tid={`flow-duesr-receive-${i.id}`} /></div>))}</div>;
}

function WentTo({ w }) {
  if (!w.paychecks_went?.length) return null;
  return (
    <div className="space-y-0.5 text-[10px] font-mono text-nex-muted break-words" data-testid={`flow-duesr-went-${w.week_ending}`}>
      {w.paychecks_went.map((p) => (
        <div key={p.paycheck_id} data-testid={`flow-duesr-went-${w.week_ending}-${p.paycheck_id.slice(0, 8)}`}>
          {p.pending ? "Awaiting employer · will go to" : "Paycheck went to"} · {money(p.gross)} → {Object.entries(p.parts).map(([k, v]) => `${k} ${money(v)}`).join(" · ") || "nothing on the ledger"}
          {Math.abs(p.unplaced) > 0.004 && <span className="text-yellow-300" data-testid={`flow-duesr-unplaced-${p.paycheck_id.slice(0, 8)}`}> · Unplaced {money(p.unplaced)}</span>}
          {p.order_note && <div className="text-amber-200/90" data-testid={`flow-duesr-order-note-${p.paycheck_id.slice(0, 8)}`}>Logged out of order by {p.order_note.by} · {p.order_note.note || "no note (super admin)"}</div>}
        </div>))}
    </div>
  );
}

export const Behind = ({ v, testid }) => (v < -0.004
  ? <span className="font-mono text-emerald-300" data-testid={testid}>Credit {money(-v)}</span>
  : <span className={`font-mono ${v > 0 ? "text-amber-200" : "text-emerald-300"}`} data-testid={testid}>{money(v)}</span>);

const LedgerNote = ({ w, rid, onDone }) => {
  const parts = [w.not_in_ledger?.length > 0 && "Typed fix not in ledger",
    (w.gap_rent || w.gap_cm) ? `Old board showed Rent ${money(w.old_rent)} · PACT Fee ${money(w.old_cm)} — waiting for a decision in the ledger difference report (Line of Credit unchanged until then)`
      : (w.hold_rent || w.hold_cm) ? `Ledger differs from the old board (Rent ${money(w.old_rent)} · PACT Fee ${money(w.old_cm)}) — decide it in the ledger difference report (Line of Credit unchanged until then)` : null].filter(Boolean);
  return w.ledger && parts.length ? <div className="text-[10px] font-mono text-amber-200/80 break-words" data-testid={`flow-duesr-ledger-note-${w.week_ending}`}>{parts.join(" · ")}
    {(w.gap_rent || w.gap_cm) ? <GapFix rid={rid} week={w.week_ending} onDone={onDone} /> : null}</div> : null;
};

function WeekCard({ w, busy, onDefer, onDone, rid, weeks, name, focus }) {
  const sa = useIsSuper();
  const offR = w.rent_deferred || w.rent_waived, offC = w.cm_deferred || w.cm_waived;
  const short = w.due && ((!offR && w.rent_paid + w.rent_pending < (w.rent_due ?? 175) - 0.005) || (!offC && w.cm_paid + w.cm_pending < (w.cm_due ?? 125) - 0.005));
  const pending = w.rent_pending + w.cm_pending > 0;
  return (
    <div data-testid={`flow-duesr-week-${w.week_ending}`} className={`p-3 rounded-md border text-sm space-y-1.5 ${short ? "border-amber-400/30 bg-amber-500/[0.04]" : "border-white/10"}`}>
      <div className="flex items-center gap-2"><span className="text-nex-silver font-medium flex-1">Week ending {day(w.week_ending)}</span>
        {w.old_portal && <span data-testid={`flow-duesr-oldportal-${w.week_ending}`} title={w.lock?.note || ""}><Chip tone="blue">Old portal</Chip></span>}{w.locked && !w.old_portal && <span data-testid={`flow-duesr-locked-${w.week_ending}`} title={`Locked by ${w.lock?.by?.name || w.lock?.by?.email || "super admin"} · ${w.lock?.note || ""}`}><Chip tone="blue">Manually corrected · locked</Chip></span>}{!w.due ? <Chip tone="grey">Outside stay</Chip> : w.rent_waived && w.cm_waived ? <Chip tone="green">Cleared · waived</Chip> : offR && offC ? <Chip tone="blue">Deferred · not owed, not paid</Chip> : w.awaiting && pending ? <Chip tone="blue">Awaiting employer{w.invoices?.[0] ? ` · #${w.invoices[0].number}${w.invoices[0].due_date ? ` · expected ${day(w.invoices[0].due_date)}` : ""}` : ""}</Chip> : short ? <Chip tone="yellow">{w.relinked && pending ? "Awaiting employer · short" : w.rent_paid + w.cm_paid > 0 ? "Partly covered" : w.paycheck ? "Short" : "No pay"} · on credit</Chip> : pending ? <Chip tone="blue">Awaiting employer</Chip> : <Chip tone="green">Covered</Chip>}</div>
      <div className="grid grid-cols-2 gap-2 text-xs text-nex-muted"><span>Rent settled <EditMoney rid={rid} w={w} field="rent_paid" value={w.rent_paid} onDone={onDone} />{w.rent_pending > 0 && <span className="text-sky-300"> + {money(w.rent_pending)} pending</span>}</span>
        <span>Case mgmt settled <EditMoney rid={rid} w={w} field="cm_paid" value={w.cm_paid} onDone={onDone} />{w.cm_pending > 0 && <span className="text-sky-300"> + {money(w.cm_pending)} pending</span>}</span>
        {w.due && <><span>Rent behind to date <Behind v={w.rent_balance} testid={`flow-duesr-rent-behind-${w.week_ending}`} /></span><span>PACT Fee behind to date <Behind v={w.cm_balance} testid={`flow-duesr-cm-behind-${w.week_ending}`} /></span></>}
        <span>Paycheck logged <span className="font-mono text-nex-silver" data-testid={`flow-duesr-paycheck-logged-${w.week_ending}`}>{money(w.paycheck_logged || 0)}</span></span>
        <span>Cash in Hand <span data-testid={`flow-duesr-cash-in-hand-${w.week_ending}`}><EditMoney rid={rid} w={w} field="cash_in_hand" value={w.cash_in_hand} onDone={onDone} /></span></span></div>
      <CashExplain rid={rid} w={w} onChanged={onDone} />
      {(w.invoices?.length > 0 || w.source === "paycheck" || w.source === "ledger" || w.override) && <div className="text-[10px] font-mono text-nex-muted break-words" data-testid={`flow-duesr-source-${w.week_ending}`}>
        {w.source === "ledger" && !w.invoices?.length ? "From the ledger" : w.source === "paycheck" ? "From logged paycheck" : w.source === "override" ? "Old-site amount" : w.invoices.map((i) => `#${i.number} ${money(i.amount)}${i.settled ? "" : " (pending)"}`).join(" · ")}{w.override && w.source !== "override" ? " · old-site amount" : ""}</div>}
      <InvoicePay w={w} onDone={onDone} />
      <InvoiceWeek w={w} onDone={onDone} />
      <WentTo w={w} />
      <LedgerNote w={w} rid={rid} onDone={onDone} />
      <LandlordTick rid={rid} w={w} onDone={onDone} />
      {w.refs?.length > 0 && <div className="text-[10px] font-mono text-sky-200/80 break-words" data-testid={`flow-duesr-moved-${w.week_ending}`}>{w.refs.map((r) => r.label).join(" · ")}</div>}
      <div className="grid grid-cols-4 gap-2 text-[11px] text-nex-muted pt-1 border-t border-white/5" data-testid={`flow-duesr-loc-${w.week_ending}`}>
        <span>LOC owed <span data-testid={`flow-duesr-loc-owed-${w.week_ending}`}><EditMoney rid={rid} w={w} field="loc_owed" value={w.loc_owed} className="text-amber-200" onDone={onDone} /></span></span>
        <span>LOC paid <span data-testid={`flow-duesr-loc-paid-${w.week_ending}`}><EditMoney rid={rid} w={w} field="loc_paid" value={w.loc_paid} className="text-emerald-300" onDone={onDone} /></span></span>
        <span>Savings <span data-testid={`flow-duesr-savings-${w.week_ending}`}><EditMoney rid={rid} w={w} field="savings_to_date" value={w.savings_to_date} className="text-sky-200" onDone={onDone} /></span></span>
        <span>Balance <span className="font-mono text-nex-silver" data-testid={`flow-duesr-loc-balance-${w.week_ending}`}>{money(w.loc_balance)}</span></span></div>
      {w.due && <SavingsSlot rid={rid} w={w} sa={sa} onDone={onDone} />}
      <StaffMoves rid={rid} w={w} weeks={weeks.filter((x) => x.due)} onDone={onDone} />
      {w.loc_owed > 0 && <div className="flex flex-wrap gap-x-3 text-[10px] font-mono text-nex-muted" data-testid={`flow-duesr-loc-pieces-${w.week_ending}`}>
        {[["rent", "Rent short", w.week_rent_owed], ["cm", "PACT Fee short", w.week_cm_owed], ["ncn", "NCN & penalties", w.loc_ncn], ["behalf", "Paid on behalf", w.loc_behalf], ...(w.loc_typed ? [["typed", "Typed on card", w.loc_typed]] : [])].map(([k, l, v]) => (
          <span key={k} data-testid={`flow-duesr-loc-${k}-${w.week_ending}`} className={v > 0 ? "text-amber-200/80" : ""}>{l} {money(v || 0)}</span>))}</div>}
      {w.due && <div className="flex flex-wrap items-center gap-4 pt-1 border-t border-white/5">
        {w.locked ? null : w.rent_waived ? <span className="text-[11px] text-emerald-300">Rent cleared</span> : <DeferBox on={w.rent_deferred} label="rent" busy={busy} onToggle={() => onDefer(w, "rent", !w.rent_deferred)} testid={`flow-duesr-defer-rent-${w.week_ending}`} />}
        {w.locked ? null : w.cm_waived ? <span className="text-[11px] text-emerald-300">Case mgmt cleared</span> : <DeferBox on={w.cm_deferred} label="case mgmt" busy={busy} onToggle={() => onDefer(w, "cm", !w.cm_deferred)} testid={`flow-duesr-defer-cm-${w.week_ending}`} />}
        <span className="ml-auto flex items-center gap-3"><UndoSelfLog rid={rid} w={w} onDone={onDone} autoPaycheck={focus?.undoWeek === w.week_ending ? focus.undoPaycheckId : null} /><UnlockWeek rid={rid} w={w} onDone={onDone} /><FixWeek rid={rid} w={w} weeks={weeks} name={name} onDone={onDone} /></span></div>}
      <FixLog w={w} />
    </div>);
}

/** One resident: every week of their stay, what was due and paid, running Line of Credit, and Defer toggles. */
export function DuesResident({ rid, quiet, params, focus }) {
  const [s, load] = useLoad(() => finApi.get(`/flow/dues/${rid}`, params), [rid, JSON.stringify(params || {})]);
  const [busy, setBusy] = useState(false);
  const [panel, setPanel] = useState(false);
  const [bal, loadBal] = useLoad(() => (quiet ? Promise.resolve(null) : finApi.get(`/residents/${rid}/balances`)), [rid]);
  const { user } = useAuth();
  const sa = useIsSuper();
  const canMove = sa || (user?.staff_permissions || []).includes("move_money");
  const refresh = () => { load(); loadBal(); };
  if (s.loading && !s.data) return quiet ? null : <Loading testid="flow-duesr-loading" />;
  if (s.error) return quiet ? null : <ErrorBox testid="flow-duesr-error" error={s.error} onRetry={load} />;
  const d = s.data;
  const onDefer = async (w, kind, deferred) => {
    setBusy(true);
    try { await finApi.post(`/flow/dues/${rid}/defer`, { week: w.week_ending, kind, deferred }); load(); toast.success(deferred ? "Deferred · taken off the total" : "Deferral removed"); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't update"); }
    finally { setBusy(false); }
  };
  return (
    <div className="space-y-4" data-testid="flow-dues-resident">
      {!quiet && <div className="flex flex-wrap items-start gap-3" data-testid="flow-duesr-actions">
        {canMove && bal.data && <MoveMoney residentId={rid} balances={bal.data.balances} onDone={refresh} />}
        <PanelBtn onClick={() => setPanel(true)} testid="flow-duesr-open-panel" label="Full Financial page · pay history & ledger fixes" />
        <ResidentMoneyPanel rid={rid} name={d.name} open={panel} onClose={() => { setPanel(false); refresh(); }} />
      </div>}
      <div className="grid gap-3 grid-cols-1 sm:grid-cols-3">
        <Box label="Line of Credit · total" value={money(d.line_of_credit)} sub={`Same as the top of the resident's finance screen and the last week's Balance · charged every stay week since move-in${d.loc_opening ? ` · includes ${money(d.loc_opening)} carried from before the ledger weeks` : ""}${(d.undecided_hold?.rent || d.undecided_hold?.cm) ? ` · behind figures differ by Rent ${money(d.undecided_hold.rent)} / PACT Fee ${money(d.undecided_hold.cm)} the old board showed but the ledger lacks — waiting for a decision in the ledger difference report` : ""}`} tone="text-amber-200" testid="flow-duesr-loc" />
        <Box label="Rent · behind (week board)" value={d.rent_behind < -0.004 ? `Credit ${money(-d.rent_behind)}` : d.rent_weeks_behind ? money(d.rent_behind) : "Paid up"} sub={`Settled ${money(d.rent_paid)} + ${money(d.rent_pending)} pending of ${money(d.rent_owed)} · ${d.weeks} weeks${d.rent_deferred ? ` · ${money(d.rent_deferred)} deferred` : ""}`} tone={d.rent_weeks_behind ? "text-amber-200" : "text-emerald-300"} testid="flow-duesr-rent" />
        <Box label="Case mgmt · behind (week board)" value={d.cm_behind < -0.004 ? `Credit ${money(-d.cm_behind)}` : d.cm_weeks_behind ? money(d.cm_behind) : "Paid up"} sub={`Settled ${money(d.cm_paid)} + ${money(d.cm_pending)} pending of ${money(d.cm_owed)}${d.cm_deferred ? ` · ${money(d.cm_deferred)} deferred` : ""}`} tone={d.cm_weeks_behind ? "text-amber-200" : "text-emerald-300"} testid="flow-duesr-cm" />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {d.weeks_detail.find((x) => x.due) && <>
          <FixWeek rid={rid} w={d.weeks_detail.find((x) => x.due)} weeks={d.weeks_detail} name={d.name} onDone={refresh} label="Move between weeks" first="move" testid="flow-duesr-move-money" /></>}
        <PlacementPanel rid={rid} weeks={d.weeks_detail} onDone={refresh} />
      </div>
      <div className={`grid gap-2 ${quiet ? "sm:grid-cols-2" : "sm:grid-cols-2 xl:grid-cols-3"}`}>{d.weeks_detail.map((w) => <WeekCard key={w.week_ending} w={w} busy={busy} onDefer={onDefer} onDone={refresh} rid={rid} weeks={d.weeks_detail} name={d.name} focus={focus} />)}</div>
    </div>
  );
}
