import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { byStatus, finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const ROWS = [["case_management", "PACT Fee", "covered by TEA"], ["rent", "Rent", "covered by TEA"], ["loan", "Line of Credit", "paid down"], ["savings", "Savings", "kept for them"], ["checking", "Cash in Hand", "real cash paid out"]];
const EMPTY = { case_management: "", rent: "", loan: "", savings: "", checking: "" };
const r2 = (v) => Math.round(v * 100) / 100;

const thisFriday = () => { const d = new Date(); d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7)); return d.toLocaleDateString("en-CA"); };

function SplitFields({ split, setSplit }) {
  return (
    <div data-testid="fin-stipend-breakdown" className="grid grid-cols-2 md:grid-cols-5 gap-2">
      {ROWS.map(([k, label, note]) => (
        <label key={k} className="space-y-1 p-2 border border-white/10 rounded-sm">
          <span className="block font-mono text-[9px] uppercase tracking-[0.16em] text-nex-muted">{label}</span>
          <input type="number" min="0" step="0.01" value={split[k]} placeholder="0.00" onChange={(e) => setSplit((x) => ({ ...x, [k]: e.target.value }))}
            data-testid={`fin-stipend-split-${k}`} className={`${field} w-full`} />
          <span className="block font-mono text-[9px] text-nex-muted">{note}</span>
        </label>
      ))}
    </div>
  );
}

function PayFrom({ value, onChange, cash }) {
  return (
    <div data-testid="fin-stipend-from" className="flex flex-wrap items-center gap-2">
      <span className="font-mono text-[10px] text-nex-muted">Pay the {money(cash)} Cash in Hand from:</span>
      {[["petty", "Petty Cash"], ["bank", "Bank"]].map(([k, l]) => (
        <button key={k} type="button" onClick={() => onChange(k)} data-testid={`fin-stipend-from-${k}`}
          className={`px-3 py-1.5 border rounded-sm font-mono text-[10px] uppercase tracking-[0.16em] ${value === k ? "border-emerald-300 text-emerald-200 bg-emerald-500/10" : "border-white/15 text-nex-muted hover:text-nex-silver"}`}>{l}</button>
      ))}
    </div>
  );
}

export default function TeaStipendForm({ onCancel, onDone }) {
  const [res, setRes] = useState([]);
  const [f, setF] = useState({ resident_id: "", week_ending: thisFriday(), amount: "", note: "" });
  const [split, setSplit] = useState(EMPTY);
  const [from, setFrom] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { finApi.get("/residents").then((d) => setRes(byStatus(d.residents))).catch(() => {}); }, []);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const g = Number(f.amount) || 0, cash = Number(split.checking) || 0;
  const left = r2(g - Object.values(split).reduce((a, v) => a + (Number(v) || 0), 0));
  const ok = f.resident_id && g > 0 && left === 0 && (cash <= 0 || from);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const d = await finApi.post("/tea-stipend", { ...f, amount: g, split: Object.fromEntries(Object.entries(split).map(([k, v]) => [k, Number(v) || 0])), from_account: from || "petty" });
      toast.success(`TEA Stipend ${d.invoice.invoice_number} created${d.paid_from ? ` · ${money(d.split.checking)} paid out from ${d.paid_from === "bank" ? "the Bank" : "Petty Cash"}` : ""}`);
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
      <SplitFields split={split} setSplit={setSplit} />
      <p data-testid="fin-stipend-left" className={`font-mono text-[10px] ${left === 0 && g > 0 ? "text-emerald-300" : "text-amber-200"}`}>
        {g <= 0 ? "Enter the stipend amount, then place every dollar." : left === 0 ? "Every dollar is placed." : `${money(Math.abs(left))} ${left > 0 ? "still to place" : "more than the stipend"}`}
      </p>
      {cash > 0 && <PayFrom value={from} onChange={setFrom} cash={cash} />}
      <input value={f.note} onChange={set("note")} placeholder="Note (optional)" data-testid="fin-stipend-note" className={`${field} w-full`} />
      <p className="font-mono text-[10px] text-nex-muted">Rent and PACT Fee are covered by TEA — never paid to the landlord or counted on the admin fee board. Only the Cash in Hand is real money, paid out when you create the stipend.</p>
      <div className="flex gap-2">
        <button type="submit" disabled={busy || !ok} data-testid="fin-stipend-submit" className={btnGold}>{busy ? "Creating…" : "Create TEA Stipend"}</button>
        <button type="button" onClick={onCancel} data-testid="fin-stipend-cancel" className="px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.16em] text-nex-muted hover:text-nex-silver">Cancel</button>
      </div>
    </form>
  );
}
