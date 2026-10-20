import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { X } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const iso = (d) => d.toISOString().slice(0, 10);
const lastWeek = () => { const d = new Date(); const sat = new Date(d); sat.setDate(d.getDate() - ((d.getDay() + 1) % 7 || 7)); const sun = new Date(sat); sun.setDate(sat.getDate() - 6); return [iso(sun), iso(sat)]; };
const bill = (r, rate) => (Number(r.reg) || 0) * rate + (Number(r.ot) || 0) * rate * 1.5;

function HoursRow({ r, rate, onChange, onRemove }) {
  const num = (k) => <input type="number" min="0" step="0.01" value={r[k]} onChange={(e) => onChange({ ...r, [k]: e.target.value })} placeholder={k === "reg" ? "Reg hrs" : "OT hrs"}
    data-testid={`labor-${k}-${r.id}`} className={`${field} w-full text-right`} />;
  return (
    <li className="grid grid-cols-[1fr_1fr_1fr_24px] sm:grid-cols-[1fr_80px_80px_90px_24px] gap-2 items-center py-1.5" data-testid={`labor-row-${r.id}`}>
      <span className="col-span-4 sm:col-span-1 text-sm text-nex-silver truncate">{r.name}</span>{num("reg")}{num("ot")}
      <span className="text-right font-mono text-xs text-nex-silver" data-testid={`labor-line-${r.id}`}>{money(bill(r, rate))}</span>
      <button type="button" onClick={onRemove} aria-label={`Remove ${r.name}`} data-testid={`labor-remove-${r.id}`} className="text-nex-muted hover:text-red-300"><X className="h-3.5 w-3.5" /></button>
    </li>
  );
}

export default function LaborInvoiceForm({ onDone, onCancel }) {
  const [start, end] = lastWeek();
  const [vendors, setVendors] = useState([]);
  const [all, setAll] = useState([]);
  const [f, setF] = useState({ vendor_id: "", period_start: start, period_end: end, invoice_date: end, bill_rate: "" });
  const [rows, setRows] = useState([]);
  const [add, setAdd] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    finApi.get("/vendors", { active: true, type: "labor" }).then((d) => setVendors(d.vendors)).catch(() => {});
    finApi.get("/residents", { status: "active" }).then((d) => setAll(d.residents)).catch(() => {});
  }, []);
  const pickVendor = async (vid) => {
    setF((x) => ({ ...x, vendor_id: vid })); setRows([]);
    if (!vid) return;
    try {
      const d = await finApi.get("/labor-invoices/prefill", { vendor_id: vid });
      setF((x) => ({ ...x, bill_rate: d.bill_rate ? String(d.bill_rate) : "" }));
      setRows(d.residents.map((r) => ({ ...r, reg: "", ot: "" })));
    } catch (e) { toast.error(finErr(e)); }
  };
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const rate = Number(f.bill_rate) || 0;
  const total = rows.reduce((s, r) => s + bill(r, rate), 0);
  const others = all.filter((r) => !rows.some((x) => x.id === r.id));
  const addRes = (id) => { const r = all.find((x) => x.id === id); if (r) setRows((x) => [...x, { id, name: `${r.first_name} ${r.last_name}`, reg: "", ot: "" }]); setAdd(""); };
  const submit = async (e) => {
    e.preventDefault(); setBusy(true);
    try {
      const inv = await finApi.post("/labor-invoices", { ...f, bill_rate: rate, lines: rows.map((r) => ({ resident_id: r.id, reg_hours: Number(r.reg) || 0, ot_hours: Number(r.ot) || 0 })) });
      toast.success(`Invoice #${inv.invoice_number} created · ${money(inv.total_amount)}`);
      onDone(inv.id);
    } catch (err) { toast.error(finErr(err)); } finally { setBusy(false); }
  };
  const L = (label, el) => <label className="space-y-1 block"><span className="nds-label-dim text-[9px]">{label}</span>{el}</label>;
  return (
    <form onSubmit={submit} data-testid="labor-inv-form" className="p-4 border border-nex-gold/30 rounded-sm space-y-3 bg-white/[0.02]">
      <div className="font-serif text-nex-silver">Resident Labor Invoice</div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        {L("Vendor", <select required value={f.vendor_id} onChange={(e) => pickVendor(e.target.value)} data-testid="labor-vendor" className={`${field} w-full`}>
          <option value="">Select vendor…</option>{vendors.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select>)}
        {L("Pay period start", <input type="date" required value={f.period_start} onChange={set("period_start")} data-testid="labor-start" className={`${field} w-full`} />)}
        {L("Pay period end", <input type="date" required value={f.period_end} onChange={set("period_end")} data-testid="labor-end" className={`${field} w-full`} />)}
        {L("Invoice date", <input type="date" required value={f.invoice_date} onChange={set("invoice_date")} data-testid="labor-date" className={`${field} w-full`} />)}
        {L("Bill rate $/hr", <input type="number" min="0.01" step="0.01" required value={f.bill_rate} onChange={set("bill_rate")} data-testid="labor-rate" className={`${field} w-full`} />)}
      </div>
      {f.vendor_id && <>
        <div className="hidden sm:grid grid-cols-[1fr_80px_80px_90px_24px] gap-2 nds-label-dim text-[9px]"><span>Resident</span><span className="text-right">Reg hrs</span><span className="text-right">OT hrs (1.5×)</span><span className="text-right">Line bill</span><span /></div>
        <ul className="divide-y divide-white/5" data-testid="labor-rows">
          {rows.map((r) => <HoursRow key={r.id} r={r} rate={rate} onChange={(n) => setRows((x) => x.map((y) => (y.id === r.id ? n : y)))} onRemove={() => setRows((x) => x.filter((y) => y.id !== r.id))} />)}
          {!rows.length && <li className="py-2 text-xs text-nex-muted">No residents found for this vendor yet. Add them below.</li>}
        </ul>
        <select value={add} onChange={(e) => addRes(e.target.value)} data-testid="labor-add-resident" className={`${field} w-full`}>
          <option value="">+ Add a resident…</option>{others.map((r) => <option key={r.id} value={r.id}>{r.first_name} {r.last_name}</option>)}</select>
      </>}
      <div className="flex items-center gap-3">
        <span className="font-mono text-sm text-nex-gold" data-testid="labor-total">Total {money(total)}</span>
        <button type="button" onClick={onCancel} data-testid="labor-cancel" className="ml-auto font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted">Cancel</button>
        <button type="submit" disabled={busy || !f.vendor_id || !rate || total <= 0} data-testid="labor-submit" className={btnGold}>{busy ? "Creating…" : "Create invoice & PDF"}</button>
      </div>
    </form>
  );
}
