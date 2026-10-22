import React, { useState } from "react";
import { Search } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { TxnCard } from "@/components/nds/windows/finance/flow/TxnCard";

/** Every entry in one category for the month, as cards. */
export function CategoryList({ cat, month, onOpen }) {
  const [state, load] = useLoad(() => finApi.get(`/flow/category/${cat.key}`, { month }), [cat.key, month]);
  const [q, setQ] = useState("");
  const [dir, setDir] = useState("all");
  const [showVoid, setShowVoid] = useState(false);
  if (state.loading && !state.data) return <Loading testid="flow-cat-loading" />;
  if (state.error) return <ErrorBox testid="flow-cat-error" error={state.error} onRetry={load} />;
  const t = q.trim().toLowerCase();
  const all = state.data.transactions;
  const hidden = all.filter((x) => x.voided || x.void_of).length;
  const rows = all.filter((x) => (showVoid || (!x.voided && !x.void_of)) && (dir === "all" || x.direction === dir) && (!t || `${x.resident_name} ${x.description} ${x.type_label} ${x.amount}`.toLowerCase().includes(t)));
  const sum = (d) => rows.filter((x) => x.direction === d && !x.voided && !x.void_of).reduce((s, x) => s + x.amount, 0);
  return (
    <div className="space-y-4" data-testid="flow-category">
      <div className="grid grid-cols-2 gap-3">
        <div className="p-3 rounded-md border border-emerald-400/20 bg-emerald-500/5"><div className="nds-label-dim text-[9px]">{cat.in_label}</div><div data-testid="flow-cat-in" className="font-mono text-lg text-emerald-300">{money(sum("credit"))}</div></div>
        <div className="p-3 rounded-md border border-red-400/20 bg-red-500/5"><div className="nds-label-dim text-[9px]">{cat.out_label}</div><div data-testid="flow-cat-out" className="font-mono text-lg text-red-300">{money(sum("debit"))}</div></div>
      </div>
      <div className="flex flex-wrap gap-2">
        <div className="relative flex-1 min-w-[200px]"><Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-nex-muted" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search resident, note or amount" data-testid="flow-cat-search" className={`${field} w-full pl-8`} /></div>
        {[["all", "All"], ["credit", cat.in_label], ["debit", cat.out_label]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setDir(k)} data-testid={`flow-cat-dir-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${dir === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}</button>))}
      </div>
      {!!hidden && <button type="button" onClick={() => setShowVoid(!showVoid)} data-testid="flow-cat-show-void" className="text-xs text-nex-muted hover:text-nex-gold">{showVoid ? "Hide" : "Show"} {hidden} voided {hidden === 1 ? "entry" : "entries"} and reversals</button>}
      {!rows.length ? <Empty testid="flow-cat-empty">No entries.</Empty> : <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">{rows.map((x) => <TxnCard key={x.id} t={x} onOpen={onOpen} />)}</div>}
    </div>
  );
}
