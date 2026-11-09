import React, { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { CreditCard } from "lucide-react";
import { apiClient, formatApiError, useAuth } from "@/lib/auth";
import { fmtUsd } from "./FinanceLayout";

const inp = "bg-black/40 border border-white/10 rounded-sm px-2 py-1.5 text-xs text-white focus:outline-none focus:border-nex-gold/60 [color-scheme:dark]";
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });
const leader = (u) => u?.role === "super_admin" || (u?.staff_permissions || []).includes("pmc");

function ChargeForm({ d, onSaved, edit, onCancel }) {
  const blank = edit
    ? { date: edit.date, amount: String(edit.amount), merchant: edit.merchant || "", category: edit.category || "Gas", person: edit.person ? `${edit.person.type}:${edit.person.id}` : "", charge_resident: !!edit.charge_resident, note: edit.note || "" }
    : { date: today(), amount: "", merchant: "", category: "Gas", person: "", charge_resident: false, note: "" };
  const [f, setF] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [p] = f.person ? [d.people.find((x) => `${x.type}:${x.id}` === f.person)] : [null];
  const groups = useMemo(() => [...new Set(d.people.map((x) => x.group))], [d.people]);
  const tid = edit ? `mc-edit-${edit.id}-` : "mc-";
  const save = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      const body = { date: f.date, amount: Number(f.amount), merchant: f.merchant, category: f.category, person_type: p.type, person_id: p.id,
        charge_resident: p.type === "resident" && f.charge_resident, note: f.note };
      if (edit) await apiClient.put(`/fin/ministry-card/${edit.id}`, body); else await apiClient.post("/fin/ministry-card/charge", body);
      toast.success(`Charge ${edit ? "updated" : "saved"}${body.charge_resident ? ` · on ${p.name}'s Line of Credit` : ""}`);
      if (!edit) setF(blank);
      onSaved();
    } catch (err) { toast.error(formatApiError(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={save} className={`grid grid-cols-2 md:grid-cols-6 gap-2 items-end ${edit ? "py-2 border-t border-nex-gold/30" : ""}`} data-testid={`${tid}charge-form`}>
      <input type="date" required max={today()} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} className={inp} data-testid={`${tid}date`} />
      <input type="number" step="0.01" min="0.01" required placeholder="Amount" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} className={`${inp} font-mono`} data-testid={`${tid}amount`} />
      <input required placeholder="Merchant (e.g. Shell)" value={f.merchant} onChange={(e) => setF({ ...f, merchant: e.target.value })} className={inp} data-testid={`${tid}merchant`} />
      <select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} className={inp} data-testid={`${tid}category`}>{d.categories.map((c) => <option key={c}>{c}</option>)}</select>
      <select required value={f.person} onChange={(e) => setF({ ...f, person: e.target.value, charge_resident: false })} className={`${inp} md:col-span-2`} data-testid={`${tid}person`}>
        <option value="">For who? (required)</option>
        {groups.map((g) => <optgroup key={g} label={g}>{d.people.filter((x) => x.group === g).map((x) => <option key={`${x.type}:${x.id}`} value={`${x.type}:${x.id}`}>{x.name}</option>)}</optgroup>)}
      </select>
      <input placeholder="Note (optional)" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} className={`${inp} col-span-2 md:col-span-3`} data-testid={`${tid}note`} />
      <label className={`flex items-center gap-2 text-xs col-span-2 ${p?.type === "resident" ? "text-white" : "text-nex-muted/50"}`}>
        <input type="checkbox" disabled={p?.type !== "resident"} checked={f.charge_resident} onChange={(e) => setF({ ...f, charge_resident: e.target.checked })} data-testid={`${tid}charge-resident`} />
        Charge the resident (adds to their Line of Credit)</label>
      <div className="flex gap-2">
        <button type="submit" disabled={busy || !p} className="tick-btn-primary text-xs !py-2 flex-1" data-testid={`${tid}charge-save`}>{busy ? "Saving…" : edit ? "Save changes" : "Add charge"}</button>
        {edit && <button type="button" onClick={onCancel} className="text-xs text-nex-muted hover:text-white px-2" data-testid={`${tid}cancel`}>Cancel</button>}
      </div>
    </form>
  );
}

function Row({ x, onVoid, onEdit }) {
  const pay = x.kind === "payment";
  return (
    <div className={`flex items-start gap-3 py-2 border-t border-white/5 text-xs ${x.voided ? "opacity-40 line-through" : ""}`} data-testid={`mc-row-${x.id}`}>
      <div className="flex-1 min-w-0">
        <div className="text-white">{x.date} · {pay ? "Card payment from …1403" : `${x.category} · ${x.merchant}`}</div>
        <div className="text-nex-muted truncate">{pay ? x.note : <>For {x.person?.name}{x.charge_resident && <span className="text-amber-200"> · charged to resident (Line of Credit)</span>}{x.note ? ` · ${x.note}` : ""}</>} · by {x.by?.name}</div>
      </div>
      <div className={`font-mono ${pay ? "text-emerald-300" : "text-white"}`}>{pay ? "−" : "+"}{fmtUsd(x.amount)}</div>
      {!x.voided && !pay && <button type="button" onClick={() => onEdit(x)} className="text-[10px] text-nex-muted hover:text-nex-gold" data-testid={`mc-edit-${x.id}`}>Edit</button>}
      {!x.voided && <button type="button" onClick={() => onVoid(x)} className="text-[10px] text-nex-muted hover:text-red-300" data-testid={`mc-void-${x.id}`}>Void</button>}
    </div>
  );
}

export const MinistryCard = ({ onChange }) => {
  const { user } = useAuth();
  const [d, setD] = useState(null);
  const [pay, setPay] = useState({ date: today(), amount: "", note: "" });
  const [showVoid, setShowVoid] = useState(false);
  const [editing, setEditing] = useState(null);
  const load = useCallback(() => { apiClient.get("/fin/ministry-card").then((r) => setD(r.data)).catch(() => setD(false)); }, []);
  useEffect(() => { if (leader(user)) load(); }, [user, load]);
  if (!leader(user) || !d) return null;
  const done = () => { load(); onChange?.(); };
  const payNow = async (e) => {
    e.preventDefault();
    try { await apiClient.post("/fin/ministry-card/payment", { ...pay, amount: Number(pay.amount) }); toast.success("Card payment recorded · out of …1403"); setPay({ ...pay, amount: "", note: "" }); done(); }
    catch (err) { toast.error(formatApiError(err)); }
  };
  const voidIt = async (x) => {
    const reason = window.prompt("Why void this entry? (at least 5 letters)");
    if (!reason) return;
    if ((reason.match(/[A-Za-z]/g) || []).length < 5) { toast.error("Write a reason of at least 5 letters"); return; }
    try { await apiClient.post(`/fin/ministry-card/${x.id}/void`, { reason }); toast.success("Voided"); done(); } catch (err) { toast.error(formatApiError(err)); }
  };
  return (
    <div className="mt-5 border border-white/10 rounded-sm p-4 space-y-3" data-testid="ministry-card">
      <div className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
        <div className="flex items-center gap-2 font-semibold"><CreditCard size={16} className="text-nex-gold" /> Ministry Card …{d.last4}</div>
        <span className="text-xs text-nex-muted">Owed <b className="font-mono text-white text-base" data-testid="mc-owed">{fmtUsd(d.owed)}</b></span>
        <span className="text-xs text-nex-muted">Limit {fmtUsd(d.limit)} · Available <b className="font-mono text-white" data-testid="mc-available">{fmtUsd(d.available)}</b></span>
        <span className="text-xs text-nex-muted">Charged to residents {fmtUsd(d.to_residents)}</span>
        <span className="text-[10px] text-nex-muted ml-auto">Opening {fmtUsd(d.opening_balance)} as of {d.as_of} · statement: {fmtUsd(d.statement?.due || 0)} due {d.statement?.due_date}, bank showed {fmtUsd(d.statement?.available || 0)} available (pending charges)</span>
      </div>
      <ChargeForm d={d} onSaved={done} />
      <form onSubmit={payNow} className="flex flex-wrap items-center gap-2" data-testid="mc-pay-form">
        <span className="mono-label">Pay the card from …1403</span>
        <input type="date" required max={today()} value={pay.date} onChange={(e) => setPay({ ...pay, date: e.target.value })} className={inp} data-testid="mc-pay-date" />
        <input type="number" step="0.01" min="0.01" required placeholder="Amount" value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} className={`${inp} font-mono w-28`} data-testid="mc-pay-amount" />
        <input placeholder="Note / confirmation #" value={pay.note} onChange={(e) => setPay({ ...pay, note: e.target.value })} className={`${inp} flex-1 min-w-[160px]`} data-testid="mc-pay-note" />
        <button type="submit" className="tick-btn-primary text-xs !py-2" data-testid="mc-pay-save">Record payment</button>
      </form>
      <div className="max-h-72 overflow-y-auto" data-testid="mc-rows">
        <label className="flex items-center gap-1.5 text-[10px] text-nex-muted mb-1"><input type="checkbox" checked={showVoid} onChange={(e) => setShowVoid(e.target.checked)} data-testid="mc-show-voided" />Show voided</label>
        {d.rows.length ? d.rows.filter((x) => showVoid || !x.voided).map((x) => editing === x.id
          ? <ChargeForm key={x.id} d={d} edit={x} onCancel={() => setEditing(null)} onSaved={() => { setEditing(null); done(); }} />
          : <Row key={x.id} x={x} onVoid={voidIt} onEdit={(r) => setEditing(r.id)} />) : <p className="text-xs text-nex-muted py-2" data-testid="mc-empty">No charges yet.</p>}
      </div>
    </div>
  );
};
