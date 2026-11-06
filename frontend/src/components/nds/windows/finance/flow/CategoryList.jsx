import React, { useState } from "react";
import { Search } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { TxnCard } from "@/components/nds/windows/finance/flow/TxnCard";
import { PayLandlordButton } from "@/components/nds/windows/finance/flow/PayLandlord";
import { LandlordByMonth } from "@/components/nds/windows/finance/flow/LandlordByMonth";
import { LineDialog, MatchInvoices } from "@/components/nds/windows/finance/flow/LineDialog";
import { StatusChip, StatusStrip, statusOf } from "@/components/nds/windows/finance/flow/ResidentStatus";

/** Every entry in one category for the month, as cards. */
export function CategoryList({ cat, params, onOpen, part: partIn, onPart }) {
  const [state, load] = useLoad(() => finApi.get(`/flow/category/${cat.key}`, params), [cat.key]);
  const [q, setQ] = useState("");
  const [dir, setDir] = useState("all");
  const [showVoid, setShowVoid] = useState(false);
  const [vs, setVs] = useState("all");
  const [st, setSt] = useState("all");
  const [partOwn, setPartOwn] = useState(null);
  const [line, setLine] = useState(null);
  const part = partIn ?? partOwn;
  const setPart = onPart || setPartOwn;
  if (state.loading && !state.data) return <Loading testid="flow-cat-loading" />;
  if (state.error) return <ErrorBox testid="flow-cat-error" error={state.error} onRetry={load} />;
  const t = q.trim().toLowerCase();
  const parts = state.data.parts || [];
  const pk = part || parts[0]?.key;
  const all = parts.length ? state.data.transactions.filter((x) => x.part === pk) : state.data.transactions;
  const hidden = all.filter((x) => x.voided || x.void_of).length;
  const rows = all.filter((x) => (showVoid || (!x.voided && !x.void_of)) && (dir === "all" || x.direction === dir) && (vs === "all" || (x.vendor_status || "received") === vs) && (!t || `${x.resident_name} ${x.description} ${x.type_label} ${x.amount}`.toLowerCase().includes(t)));
  const sum = (d, st) => rows.filter((x) => x.direction === d && !x.voided && !x.void_of && (!parts.length || x.pay_status !== "waiting") && (!st || (x.vendor_status || "received") === st)).reduce((s, x) => s + x.amount, 0);
  const unpaid = rows.filter((x) => parts.length && x.pay_status === "waiting" && x.direction === "credit" && !x.voided && !x.void_of).reduce((s, x) => s + x.amount, 0);
  const pay = cat.key === "paychecks";
  const smap = state.data.resident_status || {};
  const shown = pay && st !== "all" ? rows.filter((x) => statusOf(smap, x) === st) : rows;
  const badge = (x) => <StatusChip st={statusOf(smap, x)} onPick={setSt} testid={`flow-row-status-${x.id}`} />;
  return (
    <div className="space-y-4" data-testid="flow-category">
      {!!parts.length && <div className="flex flex-wrap items-center gap-2" data-testid="flow-cat-parts">
        {parts.map((p) => (
          <button key={p.key} type="button" onClick={() => setPart(p.key)} data-testid={`flow-cat-part-${p.key}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] transition-colors ${pk === p.key ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`}>{p.label}</button>))}
        <MatchInvoices onDone={load} />
        {pk === "rent" && <PayLandlordButton onChanged={load} />}
        {parts.find((p) => p.key === pk)?.limit && <span className="text-[11px] text-nex-muted" data-testid="flow-cat-limit">Lines or weekly totals over {money(parts.find((p) => p.key === pk).limit)} get a Check amount tag</span>}
      </div>}
      {pk === "rent" && <LandlordByMonth reload={state} onPaid={load} />}
      <div className="grid grid-cols-2 gap-3">
        <div className="p-3 rounded-md border border-emerald-400/20 bg-emerald-500/5"><div className="nds-label-dim text-[9px]">{cat.in_label}</div><div data-testid="flow-cat-in" className="font-mono text-lg text-emerald-300">{money(sum("credit"))}</div></div>
        <div className="p-3 rounded-md border border-red-400/20 bg-red-500/5"><div className="nds-label-dim text-[9px]">{cat.out_label}</div><div data-testid="flow-cat-out" className="font-mono text-lg text-red-300">{money(sum("debit"))}</div></div>
      </div>
      {unpaid > 0 && <div className="text-xs text-amber-300" data-testid="flow-cat-unpaid">Waiting on invoice payment {money(unpaid)} · not added to the total until the invoice is paid</div>}
      {pay && <div className="flex flex-wrap items-center gap-3 text-xs" data-testid="flow-cat-vendor">
        <span className="text-emerald-300" data-testid="flow-cat-received">Received {money(sum("credit", "received"))}</span>
        <span className="text-amber-300" data-testid="flow-cat-waiting">Waiting on vendor {money(sum("credit", "waiting"))}</span>
        {[["all", "All"], ["received", "Received"], ["waiting", "Waiting"]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setVs(k)} data-testid={`flow-cat-vs-${k}`} className={`px-2 py-1 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${vs === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}</button>))}
      </div>}
      {pay && <p className="text-[11px] text-nex-muted -mt-2" data-testid="flow-cat-totals-note">Totals are for the whole list.</p>}
      {pay && <StatusStrip rows={rows} map={smap} value={st} onChange={setSt} shown={shown.length} />}
      <div className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[200px]"><Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-nex-muted" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search resident, note or amount" data-testid="flow-cat-search" className={`${field} w-full pl-8`} /></div>
        {[["all", "All"], ["credit", cat.in_label], ["debit", cat.out_label]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setDir(k)} data-testid={`flow-cat-dir-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${dir === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}</button>))}
      </div>
      {!!hidden && <button type="button" onClick={() => setShowVoid(!showVoid)} data-testid="flow-cat-show-void" className="text-xs text-nex-muted hover:text-nex-gold">{showVoid ? "Hide" : "Show"} {hidden} voided {hidden === 1 ? "entry" : "entries"} and reversals</button>}
      {!shown.length ? <Empty testid="flow-cat-empty">No entries.</Empty> : <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">{shown.map((x) => (pay ? <div key={x.id} className="relative min-w-0">
          <span data-testid={`flow-cat-chip-${x.id}`} className={`absolute top-1 right-1 z-10 px-1.5 py-0.5 rounded-sm font-mono text-[9px] uppercase tracking-[0.12em] ${x.vendor_status === "waiting" ? "bg-amber-500/20 text-amber-200" : "bg-emerald-500/15 text-emerald-200"}`}>{x.vendor_status === "waiting" ? "Waiting" : "Received"}</span>
          <TxnCard t={x} badge={badge(x)} onOpen={x.from_vendor ? () => {} : onOpen} /></div> : <TxnCard key={x.id} t={x} onOpen={onOpen} onLine={parts.length ? setLine : null} />))}</div>}
      {line && <LineDialog t={line} rows={all} onClose={() => setLine(null)} onChanged={load} />}
    </div>
  );
}
