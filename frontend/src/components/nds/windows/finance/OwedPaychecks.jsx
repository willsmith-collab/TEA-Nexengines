import React, { useState } from "react";
import { toast } from "sonner";
import { CheckCheck } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, Chip, field } from "@/components/nds/windows/finance/parts";
import { SPLIT_KEYS } from "@/components/nds/windows/finance/PaycheckForm";

function OwedRow({ o, onDone }) {
  const [split, setSplit] = useState(null);
  const [dismiss, setDismiss] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn, msg) => { setBusy(true); try { await fn(); toast.success(msg); onDone(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); } };
  const s = split || o.split;
  const left = Math.round((o.line_pay - Object.values(s).reduce((a, v) => a + (Number(v) || 0), 0)) * 100) / 100;
  const create = () => run(() => finApi.post(`/paychecks-owed/${o.line_id}`, split ? { split: Object.fromEntries(Object.entries(split).map(([k, v]) => [k, Number(v) || 0])) } : {}),
    `Paycheck created for ${o.resident_name} · waiting for verification`);
  const hrs = o.reg_hours != null ? `${o.reg_hours} hrs${o.ot_hours ? ` + ${o.ot_hours} OT` : ""}${o.pay_rate ? ` @ ${money(o.pay_rate)}` : ""}` : "";
  return (
    <li className="py-3 space-y-2" data-testid={`owed-${o.line_id}`}>
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="text-sm text-nex-silver font-medium">{o.resident_name} {o.legacy && <Chip tone="grey">Old platform</Chip>}</div>
          <div className="text-xs text-nex-muted">{o.vendor_name} · invoice #{o.invoice_number} · work {o.period_start} → {o.period_end}{hrs && ` · ${hrs}`}</div>
          <div className="font-mono text-[10px] text-nex-muted">Split: {SPLIT_KEYS.filter(([k]) => Number(s[k])).map(([k, l]) => `${l} ${money(Number(s[k]))}`).join(" · ")}</div>
        </div>
        <span className="font-mono text-sm text-emerald-300" data-testid={`owed-amount-${o.line_id}`}>{money(o.line_pay)}</span>
      </div>
      {split && <div className="grid grid-cols-2 sm:grid-cols-5 gap-2" data-testid={`owed-split-${o.line_id}`}>
        {SPLIT_KEYS.map(([k, l]) => <label key={k} className="space-y-0.5 block"><span className="nds-label-dim text-[9px]">{l}</span>
          <input type="number" min="0" step="0.01" value={split[k]} onChange={(e) => setSplit((x) => ({ ...x, [k]: e.target.value }))} data-testid={`owed-split-${k}-${o.line_id}`} className={`${field} w-full`} /></label>)}
        <span className={`col-span-full font-mono text-[11px] ${left === 0 ? "text-emerald-300" : "text-yellow-300"}`}>{left === 0 ? "Split balanced" : `${money(left)} left to split`}</span>
      </div>}
      {dismiss !== null && <div className="flex flex-wrap gap-2">
        <input autoFocus value={dismiss} onChange={(e) => setDismiss(e.target.value)} placeholder="Why no paycheck? e.g. paid on the old platform" data-testid={`owed-dismiss-note-${o.line_id}`} className={`${field} flex-1 min-w-[200px]`} />
        <button type="button" disabled={busy || !dismiss.trim()} onClick={() => run(() => finApi.post(`/paychecks-owed/${o.line_id}/dismiss`, { note: dismiss }), "Cleared · no paycheck needed")} data-testid={`owed-dismiss-confirm-${o.line_id}`} className={btnGold}>Clear line</button>
        <button type="button" onClick={() => setDismiss(null)} className="font-mono text-[10px] uppercase text-nex-muted">Cancel</button>
      </div>}
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy || left !== 0} onClick={create} data-testid={`owed-create-${o.line_id}`} className={btnGold}>{busy ? "Creating…" : "Create paycheck"}</button>
        <button type="button" onClick={() => setSplit(split ? null : { ...o.split })} data-testid={`owed-edit-split-${o.line_id}`} className="px-3 py-1.5 border border-white/15 rounded-sm font-mono text-[10px] uppercase tracking-[0.14em] text-nex-silver">{split ? "Use default split" : "Edit split"}</button>
        {dismiss === null && <button type="button" onClick={() => setDismiss("")} data-testid={`owed-dismiss-${o.line_id}`} className="px-3 py-1.5 border border-white/15 rounded-sm font-mono text-[10px] uppercase tracking-[0.14em] text-nex-muted">Already paid</button>}
      </div>
    </li>
  );
}

export function OwedPaychecks({ data, reload }) {
  const [busy, setBusy] = useState(false);
  const all = async () => {
    if (!window.confirm(`Create ${data.count} paychecks (${money(data.total)}) with the default split? They will wait for verification.`)) return;
    setBusy(true);
    try { const r = await finApi.post("/paychecks-owed/bulk/create-all", { line_ids: data.owed.map((o) => o.line_id) }); toast.success(`${r.created} paychecks created${r.skipped.length ? ` · ${r.skipped.length} skipped` : ""}`); reload(); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-2" data-testid="owed-paychecks">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-nex-silver" data-testid="owed-summary">{data.count} paychecks owed · {money(data.total)}</span>
        {data.count > 0 && <button type="button" disabled={busy} onClick={all} data-testid="owed-create-all" className={`${btnGold} ml-auto inline-flex items-center gap-1.5`}><CheckCheck className="h-3 w-3" /> {busy ? "Creating…" : "Create all"}</button>}
      </div>
      <p className="text-[11px] text-nex-muted">From each vendor invoice's resident pay. Default split: Rent $175, Case Mgmt $125, the rest Cash in Hand. New paychecks wait for verification before anything posts to the ledger.</p>
      {data.count ? <ul className="divide-y divide-white/10">{data.owed.map((o) => <OwedRow key={o.line_id} o={o} onDone={reload} />)}</ul>
        : <p className="text-sm text-nex-muted" data-testid="owed-empty">Every invoice line has a paycheck.</p>}
    </div>
  );
}
