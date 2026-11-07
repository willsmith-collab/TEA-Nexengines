import React, { useMemo, useState } from "react";
import { ArrowLeft, EyeOff, Plus } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnGreen, Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { SPLIT_KEYS } from "@/components/nds/windows/finance/PaycheckForm";
import { PaycheckRow } from "@/components/nds/windows/finance/PaychecksTab";

const blankSplit = () => Object.fromEntries(SPLIT_KEYS.map(([k]) => [k, ""]));

function MissingLine({ o, onDone }) {
  const [split, setSplit] = useState(blankSplit);
  const [hide, setHide] = useState(null);
  const [busy, setBusy] = useState(false);
  const total = Object.values(split).reduce((a, v) => a + (Number(v) || 0), 0);
  const left = Math.round((o.line_pay - total) * 100) / 100;
  const run = async (fn, msg) => { setBusy(true); try { await fn(); toast.success(msg); onDone(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); } };
  const add = () => run(() => finApi.post(`/paychecks-owed/${o.line_id}`, { entry: "paycheck_intake", split: Object.fromEntries(Object.entries(split).map(([k, v]) => [k, Number(v) || 0])) }),
    `Invoice ${o.invoice_number} paycheck added · waiting for approval`);
  return (
    <li data-testid={`legacy-line-${o.line_id}`} className="p-3 border border-white/10 rounded-sm space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-nex-silver">{o.vendor_name} · #{o.invoice_number}</span>
        <span className="font-mono text-[10px] text-nex-muted">{o.period_start} → {o.period_end}</span>
        <span className="ml-auto font-mono text-nex-gold">{money(o.line_pay)}</span>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
        {SPLIT_KEYS.map(([k, l]) => (
          <label key={k} className="space-y-1"><span className="nds-label-dim text-[9px]">{l}</span>
            <input type="number" min="0" step="0.01" value={split[k]} onChange={(e) => setSplit((x) => ({ ...x, [k]: e.target.value }))} data-testid={`legacy-split-${k}-${o.line_id}`} className={`${field} w-full`} /></label>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span data-testid={`legacy-left-${o.line_id}`} className={`font-mono text-[11px] ${left === 0 ? "text-emerald-300" : "text-yellow-300"}`}>{left === 0 ? "Split balanced" : left < 0 ? `${money(-left)} over` : `${money(left)} left to split`}</span>
        <button type="button" disabled={busy || left !== 0} onClick={add} data-testid={`legacy-add-${o.line_id}`} className={`${btnGreen} ml-auto inline-flex items-center gap-1.5`}><Plus className="h-3 w-3" /> Add paycheck</button>
        {hide === null && <button type="button" onClick={() => setHide("")} data-testid={`legacy-hide-${o.line_id}`} className={`${btnGold} inline-flex items-center gap-1.5`}><EyeOff className="h-3 w-3" /> Hide · not needed</button>}
      </div>
      {hide !== null && (
        <div className="flex flex-wrap gap-2">
          <input autoFocus value={hide} onChange={(e) => setHide(e.target.value)} placeholder="Why? e.g. duplicate, already logged, wrong invoice" data-testid={`legacy-hide-note-${o.line_id}`} className={`${field} flex-1 min-w-[200px]`} />
          <button type="button" disabled={busy || hide.trim().length < 5} onClick={() => run(() => finApi.post(`/paychecks-owed/${o.line_id}/dismiss`, { note: hide }), "Hidden from the list")} data-testid={`legacy-hide-confirm-${o.line_id}`} className={btnGold}>Hide</button>
          <button type="button" onClick={() => setHide(null)} className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
        </div>
      )}
    </li>
  );
}

function ResidentBlock({ rid, name, lines, onChanged }) {
  const [hideVoided, setHideVoided] = useState(true);
  const [state, load] = useLoad(() => finApi.get("/paychecks", { resident_id: rid, view: "all" }), [rid]);
  const changed = () => { load(); onChanged(); };
  const pcs = (state.data?.paychecks || []).filter((p) => !hideVoided || p.status !== "voided");
  const voided = (state.data?.paychecks || []).filter((p) => p.status === "voided").length;
  return (
    <section data-testid={`legacy-resident-${rid}`} className="space-y-3 p-4 border border-nex-gold/20 rounded-sm">
      <div className="font-serif text-nex-silver text-lg">{name}</div>
      <div className="nds-label-dim text-[9px]">{lines.length ? `Old-portal invoices with no paycheck · ${lines.length}` : "All old-portal invoices handled · approve or void below"}</div>
      <ul className="space-y-2">{lines.map((o) => <MissingLine key={o.line_id} o={o} onDone={changed} />)}</ul>
      <div className="flex items-center gap-3 pt-2">
        <span className="nds-label-dim text-[9px]">All of {name.split(" ")[0]}'s paychecks · check for duplicates</span>
        <label className="ml-auto inline-flex items-center gap-1.5 font-mono text-[10px] uppercase text-nex-muted cursor-pointer">
          <input type="checkbox" checked={hideVoided} onChange={(e) => setHideVoided(e.target.checked)} data-testid={`legacy-hide-voided-${rid}`} className="accent-[#d4af37]" /> Hide voided ({voided})
        </label>
      </div>
      {state.loading && !state.data ? <Loading testid={`legacy-pcs-loading-${rid}`} /> : state.error ? <ErrorBox error={state.error} onRetry={load} />
        : <ul data-testid={`legacy-pcs-${rid}`} className="divide-y divide-white/10 border border-white/5">{pcs.map((p) => <PaycheckRow key={p.id} pc={p} onChanged={changed} inCampus />)}</ul>}
    </section>
  );
}

/** Super admin: old-portal invoice lines that never got a paycheck, with each resident's full paycheck list to spot duplicates. */
export default function LegacyMissing({ onBack }) {
  const [state, load] = useLoad(() => finApi.get("/paychecks-owed"), []);
  const seen = React.useRef({});
  const groups = useMemo(() => {
    const g = {};
    (state.data?.owed || []).filter((o) => o.legacy).forEach((o) => { (g[o.resident_id] = g[o.resident_id] || { name: o.resident_name, lines: [] }).lines.push(o); });
    Object.entries(g).forEach(([rid, x]) => { seen.current[rid] = x.name; });
    Object.entries(seen.current).forEach(([rid, name]) => { g[rid] = g[rid] || { name, lines: [] }; });  // stays on screen so its new paycheck can be approved or voided
    return Object.entries(g).sort((a, b) => a[1].name.localeCompare(b[1].name));
  }, [state.data]);
  return (
    <div data-testid="legacy-missing" className="flex flex-col h-full">
      <div className="px-5 py-3 border-b border-white/10 flex items-center gap-3">
        <button type="button" onClick={onBack} data-testid="legacy-back" className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-[0.2em] text-nex-muted hover:text-nex-gold"><ArrowLeft className="h-3.5 w-3.5" /> Back</button>
        <span className="text-nex-silver">Missing from old portal</span>
        <span className="ml-auto text-[11px] text-nex-muted">Add each paycheck (it waits for your approval), or hide it if it's a duplicate.</span>
      </div>
      <div className="flex-1 overflow-y-auto p-5 space-y-4">
        {state.loading && !state.data ? <Loading testid="legacy-loading" /> : state.error ? <ErrorBox error={state.error} onRetry={load} />
          : groups.length ? groups.map(([rid, g]) => <ResidentBlock key={rid} rid={rid} name={g.name} lines={g.lines} onChanged={load} />)
          : <Empty testid="legacy-empty">Every old-portal invoice has a paycheck.</Empty>}
      </div>
    </div>
  );
}
