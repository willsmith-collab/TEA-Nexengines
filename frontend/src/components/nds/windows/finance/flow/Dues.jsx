import React, { useState } from "react";
import { Home, Search, Briefcase, ChevronDown, ChevronUp } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { Chip, Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { day } from "@/components/nds/windows/finance/flow/TxnCard";

const Box = ({ label, value, sub, tone = "text-nex-silver", testid }) => (
  <div data-testid={testid} className="p-4 rounded-md border border-white/10 bg-white/[0.03]"><div className="nds-label-dim text-[9px]">{label}</div>
    <div className={`font-mono text-xl tabular-nums ${tone}`}>{value}</div>{sub && <div className="text-[11px] text-nex-muted mt-0.5">{sub}</div>}</div>
);

/** Home card: this month's rent + case management, and how many residents are behind. */
export function DuesCard({ params, onOpen }) {
  const [s] = useLoad(() => finApi.get("/flow/dues", params), [JSON.stringify(params)]);
  const d = s.data;
  return (
    <button type="button" onClick={onOpen} data-testid="flow-open-dues" className="w-full text-left p-5 rounded-md border border-sky-400/30 bg-sky-500/[0.05] hover:bg-sky-500/10 transition-colors space-y-3">
      <div className="flex items-center gap-2"><Home className="h-5 w-5 text-sky-300" /><span className="text-nex-silver font-semibold flex-1">Rent & case management</span>
        {d && <span className="text-xs text-nex-muted">{d.counts.rent_unpaid} behind on rent · {d.counts.cm_unpaid} behind on case mgmt</span>}</div>
      {!d ? <div className="text-xs text-nex-muted">Loading…</div> : (
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4 text-sm">
          <div><div className="nds-label-dim text-[9px]">Rent collected · {d.week ? "week" : "month"}</div><div className="font-mono text-sky-200">{money(d.month_totals.rent_collected)} <span className="text-nex-muted text-xs">of {money(d.month_totals.rent_expected)}</span></div></div>
          <div><div className="nds-label-dim text-[9px]">Owed to landlord</div><div className="font-mono text-orange-200">{money(d.to_date.owed_to_landlord)}</div></div>
          <div><div className="nds-label-dim text-[9px]">Case mgmt collected · {d.week ? "week" : "month"}</div><div className="font-mono text-emerald-300">{money(d.month_totals.cm_collected)} <span className="text-nex-muted text-xs">of {money(d.month_totals.cm_expected)}</span></div></div>
          <div><div className="nds-label-dim text-[9px]">Case mgmt to date</div><div className="font-mono text-emerald-300">{money(d.to_date.cm_collected)}</div></div>
        </div>)}
    </button>
  );
}

function ResCard({ x, onOpen }) {
  return (
    <button type="button" onClick={() => onOpen(x)} data-testid={`flow-dues-res-${x.id}`} className="w-full min-w-0 text-left p-4 rounded-md border border-white/10 bg-white/[0.02] hover:border-nex-gold/40 transition-colors space-y-2">
      <div className="flex items-center gap-2"><span className="text-nex-silver font-medium flex-1 truncate">{x.name}</span><span className="text-[10px] font-mono text-nex-muted">since {day(x.move_in)} · {x.weeks} paid wk</span></div>
      <div className="grid grid-cols-2 gap-2 text-sm">
        <div><div className="nds-label-dim text-[9px] flex items-center gap-1"><Home className="h-3 w-3" />Rent</div>{x.rent_weeks_behind ? <div className="font-mono text-red-300">{money(x.rent_behind)} <span className="text-xs">· {x.rent_weeks_behind} wk</span></div> : <Chip tone="green">Paid up</Chip>}</div>
        <div><div className="nds-label-dim text-[9px] flex items-center gap-1"><Briefcase className="h-3 w-3" />Case mgmt</div>{x.cm_weeks_behind ? <div className="font-mono text-red-300">{money(x.cm_behind)} <span className="text-xs">· {x.cm_weeks_behind} wk</span></div> : <Chip tone="green">Paid up</Chip>}</div>
      </div>
    </button>
  );
}

/** Rent collected from residents minus every check recorded to the landlord; expands to the check list. */
function LandlordBox({ d }) {
  const [open, setOpen] = useState(false);
  const checks = d.landlord_checks || [];
  return (
    <div data-testid="flow-dues-landlord" className="p-4 rounded-md border border-white/10 bg-white/[0.03] col-span-2 xl:col-span-1">
      <div className="nds-label-dim text-[9px]">Rent owed to landlord (to date)</div>
      <div className="font-mono text-xl tabular-nums text-orange-200" data-testid="flow-dues-landlord-owed">{money(d.owed_to_landlord)}</div>
      <div className="text-[11px] text-nex-muted mt-0.5">Rent collected {money(d.rent_collected)} − checks to Kingston Hilton {money(d.landlord_paid)}</div>
      <button type="button" onClick={() => setOpen(!open)} data-testid="flow-dues-landlord-toggle" className="mt-2 flex items-center gap-1 text-[11px] text-nex-gold hover:underline">
        {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}{open ? "Hide" : "Show"} {checks.length} checks</button>
      {open && <div className="mt-2 max-h-64 overflow-y-auto space-y-1" data-testid="flow-dues-landlord-checks">
        {checks.length ? checks.map((c) => (
          <div key={c.id} data-testid={`flow-dues-landlord-check-${c.id}`} className="flex items-center gap-2 text-xs border-t border-white/5 pt-1">
            <span className="font-mono text-nex-muted w-20 shrink-0">{day(c.date)}</span>
            <span className="flex-1 truncate text-nex-muted">{c.legacy ? "Old portal" : c.notes || "Landlord check"}</span>
            <span className="font-mono text-nex-silver">{money(c.amount)}</span></div>)) : <div className="text-xs text-nex-muted">No checks recorded yet.</div>}
      </div>}
    </div>
  );
}

/** Who owes what: totals plus every active resident as a card, behind first. */
export function DuesView({ params, onResident }) {
  const [s, load] = useLoad(() => finApi.get("/flow/dues", params), []);
  const per = params.week ? "week" : "month";
  const [q, setQ] = useState("");
  const [only, setOnly] = useState("behind");
  if (s.loading && !s.data) return <Loading testid="flow-dues-loading" />;
  if (s.error) return <ErrorBox testid="flow-dues-error" error={s.error} onRetry={load} />;
  const d = s.data;
  const t = q.trim().toLowerCase();
  const rows = d.residents.filter((x) => (!t || x.name.toLowerCase().includes(t)) && (only === "all" || (only === "behind" ? x.rent_weeks_behind || x.cm_weeks_behind : only === "rent" ? x.rent_weeks_behind : x.cm_weeks_behind)));
  return (
    <div className="space-y-5" data-testid="flow-dues">
      <div className="grid gap-3 grid-cols-2 xl:grid-cols-4">
        <Box testid="flow-dues-rent-month" label={`Rent collected this ${per}`} value={money(d.month_totals.rent_collected)} sub={`Expected ${money(d.month_totals.rent_expected)} · $175 / paycheck week${d.month_totals.rent_collected > d.month_totals.rent_expected ? " · extra = more than one paycheck in a week" : ""}`} tone="text-sky-200" />
        <LandlordBox d={d.to_date} />
        <Box testid="flow-dues-cm-month" label={`Case mgmt collected this ${per}`} value={money(d.month_totals.cm_collected)} sub={`Expected ${money(d.month_totals.cm_expected)} · $125 / week`} tone="text-emerald-300" />
        <Box testid="flow-dues-cm-total" label="Case mgmt collected (to date)" value={money(d.to_date.cm_collected)} tone="text-emerald-300" />
      </div>
      <div className="grid gap-3 grid-cols-1 sm:grid-cols-3">
        <Box testid="flow-dues-count-rent" label="Not paid up on rent" value={`${d.counts.rent_unpaid} of ${d.counts.active}`} tone="text-red-300" />
        <Box testid="flow-dues-count-cm" label="Not paid up on case mgmt" value={`${d.counts.cm_unpaid} of ${d.counts.active}`} tone="text-red-300" />
        <Box testid="flow-dues-total-behind" label="Total behind" value={money(d.residents.reduce((a, x) => a + x.rent_behind + x.cm_behind, 0))} tone="text-red-300" />
      </div>
      <p className="text-xs text-nex-muted">Pay-as-you-earn: each week (ending Friday) a resident gets a verified paycheck, they owe $175 rent + $125 case management from it. A paycheck counts in the week it came in. Weeks with no paycheck aren't charged. Active residents only.</p>
      <div className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[200px]"><Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-nex-muted" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search resident" data-testid="flow-dues-search" className={`${field} w-full pl-8`} /></div>
        {[["behind", "Behind"], ["rent", "Rent"], ["cm", "Case mgmt"], ["all", "Everyone"]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setOnly(k)} data-testid={`flow-dues-filter-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${only === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}</button>))}
      </div>
      {!rows.length ? <Empty testid="flow-dues-empty">No residents match.</Empty> : <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">{rows.map((x) => <ResCard key={x.id} x={x} onOpen={onResident} />)}</div>}
    </div>
  );
}

/** One resident: week by week, what was due and what was paid, with running balances. */
export function DuesResident({ rid }) {
  const [s, load] = useLoad(() => finApi.get(`/flow/dues/${rid}`), [rid]);
  if (s.loading && !s.data) return <Loading testid="flow-duesr-loading" />;
  if (s.error) return <ErrorBox testid="flow-duesr-error" error={s.error} onRetry={load} />;
  const d = s.data;
  return (
    <div className="space-y-4" data-testid="flow-dues-resident">
      <div className="grid gap-3 grid-cols-2">
        <Box label="Rent" value={d.rent_weeks_behind ? `${money(d.rent_behind)} behind` : "Paid up"} sub={`Paid ${money(d.rent_paid)} of ${money(d.rent_owed)} · ${d.weeks} paycheck weeks of ${d.weeks_in_program}`} tone={d.rent_weeks_behind ? "text-red-300" : "text-emerald-300"} testid="flow-duesr-rent" />
        <Box label="Case management" value={d.cm_weeks_behind ? `${money(d.cm_behind)} behind` : "Paid up"} sub={`Paid ${money(d.cm_paid)} of ${money(d.cm_owed)}`} tone={d.cm_weeks_behind ? "text-red-300" : "text-emerald-300"} testid="flow-duesr-cm" />
      </div>
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{d.weeks_detail.map((w) => {
        const missed = w.due && (w.rent_paid < 175 || w.cm_paid < 125);
        return (
          <div key={w.week_ending} data-testid={`flow-duesr-week-${w.week_ending}`} className={`p-3 rounded-md border text-sm space-y-1 ${missed ? "border-red-400/30 bg-red-500/[0.04]" : "border-white/10"}`}>
            <div className="flex items-center gap-2"><span className="text-nex-silver font-medium flex-1">Week ending {day(w.week_ending)}</span>{!w.due ? <Chip tone="grey">No paycheck · not charged</Chip> : missed ? <Chip tone="red">Short</Chip> : <Chip tone="green">Paid</Chip>}</div>
            <div className="grid grid-cols-2 gap-2 text-xs text-nex-muted"><span>Rent <span className="font-mono text-nex-silver">{money(w.rent_paid)}</span></span><span>Case mgmt <span className="font-mono text-nex-silver">{money(w.cm_paid)}</span></span>
              {w.due && <><span>Rent balance <span className={`font-mono ${w.rent_balance > 0 ? "text-red-300" : "text-emerald-300"}`}>{money(w.rent_balance)}</span></span><span>CM balance <span className={`font-mono ${w.cm_balance > 0 ? "text-red-300" : "text-emerald-300"}`}>{money(w.cm_balance)}</span></span></>}</div>
          </div>);
      })}</div>
    </div>
  );
}
