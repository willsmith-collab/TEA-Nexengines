import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { cvApi, cvErr, money } from "@/lib/vendorApi";
import { inputCls } from "@/pages/partner/PartnerLoginPage";

const today = () => new Date().toISOString().slice(0, 10);
const STATUS = { submitted: "text-amber-300", approved: "text-emerald-300", returned: "text-red-300" };
const Status = ({ s, note }) => <span className={`text-xs ${STATUS[s] || ""}`}>{s === "submitted" ? "Waiting for TEA" : s === "approved" ? "Approved" : `Sent back${note ? ` · ${note}` : ""}`}</span>;
const Pick = ({ rows, value, onChange, testid }) => (
  <select data-testid={testid} value={value} onChange={(e) => onChange(e.target.value)} className={inputCls}>
    <option value="">Which worker?</option>{rows.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select>
);

/** Log hours per worker per day; TEA reviews each entry. */
export function HoursTab({ workers }) {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState({ resident_id: "", date: today(), hours: "", notes: "" });
  const load = () => cvApi.get("/hours").then((d) => setRows(d.hours)).catch(() => {});
  useEffect(() => { load(); }, []);
  const save = async (e) => {
    e.preventDefault();
    try { await cvApi.post("/hours", { ...f, hours: Number(f.hours) }); toast.success("Hours logged"); setF({ ...f, hours: "", notes: "" }); load(); } catch (err) { toast.error(cvErr(err)); }
  };
  return (
    <div className="space-y-5" data-testid="vendor-hours">
      <form onSubmit={save} className="grid sm:grid-cols-[1.4fr_1fr_0.7fr] gap-3 items-end">
        <Pick rows={workers} value={f.resident_id} onChange={(v) => setF({ ...f, resident_id: v })} testid="vendor-hours-worker" />
        <input type="date" data-testid="vendor-hours-date" value={f.date} max={today()} onChange={(e) => setF({ ...f, date: e.target.value })} className={inputCls} />
        <input type="number" step="0.25" min="0.25" max="24" placeholder="Hours" data-testid="vendor-hours-hours" value={f.hours} onChange={(e) => setF({ ...f, hours: e.target.value })} className={inputCls} />
        <input placeholder="What they worked on (optional)" data-testid="vendor-hours-notes" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} className={`${inputCls} sm:col-span-2`} />
        <button type="submit" disabled={!f.resident_id || !f.hours} data-testid="vendor-hours-save" className="rounded-md bg-[#d4a017] text-black font-semibold py-3 disabled:opacity-40">Log hours</button>
      </form>
      <ul className="divide-y divide-white/5" data-testid="vendor-hours-list">
        {rows.map((x) => <li key={x.id} className="py-2 flex flex-wrap justify-between gap-2 text-sm" data-testid={`vendor-hours-row-${x.id}`}><span>{x.date} · {x.resident_name} · <b>{x.hours} h</b>{x.notes ? ` · ${x.notes}` : ""}</span><Status s={x.status} note={x.review_note} /></li>)}
        {!rows.length && <li className="py-2 text-sm text-white/40">No hours logged yet.</li>}
      </ul>
    </div>
  );
}

/** Submit an invoice for a worker and period; TEA reviews it. */
export function InvoicesTab({ workers }) {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState({ resident_id: "", period_start: "", period_end: today(), amount: "", description: "" });
  const load = () => cvApi.get("/invoices").then((d) => setRows(d.invoices)).catch(() => {});
  useEffect(() => { load(); }, []);
  const save = async (e) => {
    e.preventDefault();
    try { await cvApi.post("/invoices", { ...f, amount: Number(f.amount) }); toast.success("Invoice sent to TEA"); setF({ ...f, amount: "", description: "" }); load(); } catch (err) { toast.error(cvErr(err)); }
  };
  return (
    <div className="space-y-5" data-testid="vendor-invoices">
      <form onSubmit={save} className="grid sm:grid-cols-2 gap-3">
        <Pick rows={workers} value={f.resident_id} onChange={(v) => setF({ ...f, resident_id: v })} testid="vendor-invoice-worker" />
        <input type="number" step="0.01" min="0.01" placeholder="Amount ($)" data-testid="vendor-invoice-amount" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} className={inputCls} />
        <label className="text-xs text-white/50">From<input type="date" data-testid="vendor-invoice-start" value={f.period_start} onChange={(e) => setF({ ...f, period_start: e.target.value })} className={inputCls} /></label>
        <label className="text-xs text-white/50">To<input type="date" data-testid="vendor-invoice-end" value={f.period_end} onChange={(e) => setF({ ...f, period_end: e.target.value })} className={inputCls} /></label>
        <textarea rows={2} placeholder="What it's for (optional)" data-testid="vendor-invoice-description" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} className={`${inputCls} sm:col-span-2`} />
        <button type="submit" disabled={!f.resident_id || !f.amount || !f.period_start} data-testid="vendor-invoice-save" className="rounded-md bg-[#d4a017] text-black font-semibold py-3 disabled:opacity-40 sm:col-span-2">Submit invoice</button>
      </form>
      <ul className="divide-y divide-white/5" data-testid="vendor-invoice-list">
        {rows.map((x) => <li key={x.id} className="py-2 flex flex-wrap justify-between gap-2 text-sm" data-testid={`vendor-invoice-row-${x.id}`}><span>{x.period_start} → {x.period_end} · {x.resident_name} · <b>{money(x.amount)}</b></span><Status s={x.status} note={x.review_note} /></li>)}
        {!rows.length && <li className="py-2 text-sm text-white/40">No invoices yet.</li>}
      </ul>
    </div>
  );
}
