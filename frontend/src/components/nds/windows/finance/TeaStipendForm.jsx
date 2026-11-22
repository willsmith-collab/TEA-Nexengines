import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { byStatus, finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const ROWS = [["case_management", "PACT Fee", "covered by TEA"], ["rent", "Rent", "covered by TEA"], ["loan", "Line of Credit", "paid down"], ["checking", "Cash in Hand", "paid out later · Hand Out Cash"]];

const thisFriday = () => { const d = new Date(); d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7)); return d.toLocaleDateString("en-CA"); };

function Breakdown({ split }) {
  return (
    <div data-testid="fin-stipend-breakdown" className="grid grid-cols-2 md:grid-cols-4 gap-2">
      {ROWS.map(([k, label, note]) => (
        <div key={k} className="p-2 border border-white/10 rounded-sm">
          <span className="block font-mono text-[9px] uppercase tracking-[0.16em] text-nex-muted">{label}</span>
          <span data-testid={`fin-stipend-split-${k}`} className={`block font-mono text-sm ${k === "checking" ? "text-emerald-300" : "text-nex-silver"}`}>{money(split[k] || 0)}</span>
          <span className="block font-mono text-[9px] text-nex-muted">{note}</span>
        </div>
      ))}
    </div>
  );
}

export default function TeaStipendForm({ onCancel, onDone }) {
  const [res, setRes] = useState([]);
  const [f, setF] = useState({ resident_id: "", week_ending: thisFriday(), amount: "", note: "" });
  const [split, setSplit] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { finApi.get("/residents").then((d) => setRes(byStatus(d.residents))).catch(() => {}); }, []);
  useEffect(() => {
    setSplit(null);
    if (!f.resident_id || !f.week_ending || !(Number(f.amount) > 0)) return undefined;
    const t = setTimeout(() => finApi.get("/tea-stipend/preview", { resident_id: f.resident_id, week_ending: f.week_ending, amount: Number(f.amount) }).then((d) => setSplit(d.split)).catch(() => {}), 300);
    return () => clearTimeout(t);
  }, [f.resident_id, f.week_ending, f.amount]);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const d = await finApi.post("/tea-stipend", { ...f, amount: Number(f.amount) });
      toast.success(`TEA Stipend ${d.invoice.invoice_number} created · ${money(d.split.checking)} Cash in Hand to hand out`);
      onDone(d.invoice.id);
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} data-testid="fin-stipend-form" className="p-4 border border-emerald-400/30 rounded-sm space-y-3 bg-emerald-500/[0.03]">
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-emerald-300">TEA Stipend · TEA pays the resident directly</p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Resident</span>
          <select required value={f.resident_id} onChange={set("resident_id")} data-testid="fin-stipend-resident" className={`${field} w-full`}>
            <option value="">Pick a resident…</option>
            {res.map((r) => <option key={r.id} value={r.id}>{`${r.preferred_name || r.first_name || ""} ${r.last_name || ""}`.trim()}</option>)}
          </select></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Week ending (Friday)</span>
          <input type="date" required value={f.week_ending} onChange={set("week_ending")} data-testid="fin-stipend-week" className={`${field} w-full`} /></label>
        <label className="space-y-1"><span className="nds-label-dim text-[9px]">Stipend amount</span>
          <input type="number" min="0.01" step="0.01" required value={f.amount} onChange={set("amount")} placeholder="0.00" data-testid="fin-stipend-amount" className={`${field} w-full`} /></label>
      </div>
      <input value={f.note} onChange={set("note")} placeholder="Note (optional)" data-testid="fin-stipend-note" className={`${field} w-full`} />
      {split && <Breakdown split={split} />}
      <p className="font-mono text-[10px] text-nex-muted">Rent and PACT Fee are covered by TEA — never paid to the landlord or counted on the admin fee board. Only the Cash in Hand is real money: hand it out later from the bank or Petty Cash on the resident's Paychecks.</p>
      <div className="flex gap-2">
        <button type="submit" disabled={busy || !split} data-testid="fin-stipend-submit" className={btnGold}>{busy ? "Creating…" : "Create TEA Stipend"}</button>
        <button type="button" onClick={onCancel} data-testid="fin-stipend-cancel" className="px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.16em] text-nex-muted hover:text-nex-silver">Cancel</button>
      </div>
    </form>
  );
}
