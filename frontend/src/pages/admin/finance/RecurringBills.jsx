import React, { useCallback, useEffect, useState } from "react";
import { Repeat, X, Loader2, Pencil, Square } from "lucide-react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import { fmtUsd } from "./FinanceLayout";

export const isPmc = (user) => user?.role === "super_admin" || (user?.staff_permissions || []).includes("pmc");
const inp = "input-industrial w-full text-sm";
const blank = { vendor: "", amount: "", due_day: "1", purpose: "" };

export function RecurringPill({ bill }) {
  if (!bill.recurring) return null;
  return <span className="mono-body text-[9px] uppercase tracking-widest px-1.5 py-0.5 border border-nex-gold/40 text-nex-gold inline-flex items-center gap-1" data-testid={`bill-recurring-${bill.id}`}>
    <Repeat size={9} /> Monthly · day {bill.recurring.due_day}</span>;
}

export function MakeRecurringButton({ bill, onDone }) {
  if (bill.recurring || bill.archived) return null;
  const go = async () => {
    if (!window.confirm(`Make "${bill.vendor_name}" a monthly bill for ${fmtUsd(bill.amount)} due on day ${Number(bill.due_date.slice(8, 10))} of every month?`)) return;
    try { await apiClient.post(`/fin/recurring/from-bill/${bill.id}`); toast.success("Bill now repeats every month"); onDone(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return <button onClick={go} className="text-nex-chrome hover:text-nex-gold mr-3" title="Make recurring" data-testid={`make-recurring-${bill.id}`}><Repeat size={14} /></button>;
}

function ItemForm({ item, onSaved, onCancel }) {
  const [f, setF] = useState(item ? { vendor: item.vendor, amount: String(item.amount), due_day: String(item.due_day), purpose: item.purpose || "" } : blank);
  const [busy, setBusy] = useState(false);
  const tid = item ? `rb-edit-${item.id}` : "rb-new";
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      const body = { ...f, amount: Number(f.amount), due_day: Number(f.due_day) };
      if (item) await apiClient.patch(`/fin/recurring/items/${item.id}`, body); else await apiClient.post("/fin/recurring/items", body);
      toast.success(item ? "Recurring bill updated · unpaid upcoming bills changed too" : "Recurring bill created");
      if (!item) setF(blank);
      onSaved();
    } catch (err) { toast.error(formatApiError(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={save} className="grid grid-cols-2 md:grid-cols-6 gap-2 items-end py-2" data-testid={`${tid}-form`}>
      <input required placeholder="Vendor" value={f.vendor} onChange={set("vendor")} className={`${inp} md:col-span-2`} data-testid={`${tid}-vendor`} />
      <input required type="number" step="0.01" min="0.01" placeholder="Amount" value={f.amount} onChange={set("amount")} className={`${inp} font-mono`} data-testid={`${tid}-amount`} />
      <select value={f.due_day} onChange={set("due_day")} className={inp} data-testid={`${tid}-day`}>
        {Array.from({ length: 31 }, (_, i) => <option key={i + 1} value={i + 1}>Day {i + 1}</option>)}</select>
      <input placeholder="What it's for (optional)" value={f.purpose} onChange={set("purpose")} className={`${inp} col-span-2 md:col-span-2`} data-testid={`${tid}-purpose`} />
      <div className="flex gap-2 col-span-2 md:col-span-6 justify-end">
        {onCancel && <button type="button" onClick={onCancel} className="text-xs text-nex-muted hover:text-white px-2" data-testid={`${tid}-cancel`}>Cancel</button>}
        <button type="submit" disabled={busy} className="tick-btn-primary text-xs !py-2" data-testid={`${tid}-save`}>{busy ? "Saving…" : item ? "Save changes" : "Add recurring bill"}</button>
      </div>
    </form>
  );
}

function ItemRow({ o, pmc, onEdit, onStop }) {
  return (
    <div className={`flex items-center gap-3 py-2 border-t border-nex-border/50 text-sm ${o.active ? "" : "opacity-50"}`} data-testid={`rb-item-${o.id}`}>
      <span className="mono-body text-[10px] text-nex-gold w-14 shrink-0">Day {o.due_day}</span>
      <div className="flex-1 min-w-0"><div className="text-nex-silver truncate">{o.vendor}</div>{o.purpose && <div className="text-[11px] text-nex-muted truncate">{o.purpose}</div>}</div>
      <span className="font-mono text-nex-chrome">{fmtUsd(o.amount)}</span>
      {!o.active && <span className="mono-body text-[9px] uppercase tracking-widest text-nex-muted">Stopped</span>}
      {pmc && o.active && <>
        <button onClick={() => onEdit(o.id)} className="text-nex-chrome hover:text-nex-gold" title="Edit" data-testid={`rb-edit-btn-${o.id}`}><Pencil size={13} /></button>
        <button onClick={() => onStop(o)} className="mono-body text-[10px] uppercase tracking-widest text-nex-muted hover:text-red-300 inline-flex items-center gap-1" title="Stop" data-testid={`rb-stop-${o.id}`}><Square size={10} /> Stop</button>
      </>}
    </div>
  );
}

export function RecurringBillsPanel({ user, onClose, onChange }) {
  const [d, setD] = useState(null);
  const [editing, setEditing] = useState(null);
  const pmc = isPmc(user);
  const load = useCallback(() => apiClient.get("/fin/recurring/items").then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e))), []);
  useEffect(() => { load(); }, [load]);
  const done = () => { setEditing(null); load(); onChange(); };
  const stop = async (o) => {
    if (!window.confirm(`Stop "${o.vendor}"? Unpaid bills due after today are cancelled. Bills due today or overdue stay open so you can pay them. Paid bills stay.`)) return;
    try { const r = await apiClient.post(`/fin/recurring/items/${o.id}/stop`); toast.success(`Stopped · ${r.data.future_bills_cancelled} upcoming bill(s) cancelled`); done(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <>
      <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-[75]" onClick={onClose} />
      <div className="fixed left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 z-[80] w-full max-w-3xl px-4" data-testid="recurring-bills-panel">
        <div className="card-industrial corner-tick p-6 max-h-[85vh] overflow-y-auto">
          <div className="flex items-start justify-between mb-3">
            <div><h3 className="serif-head text-xl flex items-center gap-2"><Repeat size={16} className="text-nex-gold" /> Recurring bills</h3>
              <p className="text-xs text-nex-muted mt-1">Each one creates an unpaid bill every month on its due day. Nothing is paid automatically.</p></div>
            <button onClick={onClose} className="text-nex-muted hover:text-white" data-testid="recurring-bills-close"><X size={16} /></button>
          </div>
          {pmc && <><div className="mono-label mt-2">NEW RECURRING BILL</div><ItemForm onSaved={done} /></>}
          {!d ? <Loader2 className="animate-spin text-nex-gold mx-auto my-6" /> : <>
            <div className="mono-label mt-4 mb-1 flex justify-between"><span>{d.items.filter((x) => x.active).length} ACTIVE</span><span data-testid="recurring-monthly-total">{fmtUsd(d.monthly_total)} / month</span></div>
            {d.items.map((o) => editing === o.id
              ? <ItemForm key={o.id} item={o} onSaved={done} onCancel={() => setEditing(null)} />
              : <ItemRow key={o.id} o={o} pmc={pmc} onEdit={setEditing} onStop={stop} />)}
          </>}
        </div>
      </div>
    </>
  );
}
