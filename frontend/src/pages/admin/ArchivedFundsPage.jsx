import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import axios from "axios";
import { ArrowLeft } from "lucide-react";
import { toast } from "sonner";
import { BUCKET_LABEL, money } from "@/lib/financeApi";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/fin/archived-funds`;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
const STATUSES = [["held", "Held"], ["redirected", "Redirected"], ["written_off", "Written off"], ["returned", "Returned"], ["all", "All"]];

export default function ArchivedFundsPage() {
  const [status, setStatus] = useState("held");
  const [d, setD] = useState(null);
  const [sel, setSel] = useState([]);
  const [to, setTo] = useState("program_fee");
  const load = () => axios.get(API, { ...auth(), params: { status } }).then((r) => { setD(r.data); setSel([]); }).catch((e) => toast.error(e?.response?.data?.detail || "Couldn't load"));
  useEffect(() => { load(); }, [status]); // eslint-disable-line react-hooks/exhaustive-deps
  const go = async () => {
    try { const r = await axios.post(`${API}/redirect`, { ids: sel, to }, auth()); toast.success(`${r.data.done} fund(s) moved${r.data.skipped ? ` · ${r.data.skipped} owed amount(s) skipped (write them off instead)` : ""}`); load(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't move funds"); }
  };
  const rows = d?.funds || [];
  return (
    <main data-testid="archived-funds-page" className="min-h-screen bg-[#0b0814] text-white px-6 py-10">
      <div className="max-w-5xl mx-auto space-y-6">
        <Link to="/admin" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-[#d4a017]"><ArrowLeft className="h-3.5 w-3.5" /> Admin OS</Link>
        <div>
          <div className="font-mono text-[10px] tracking-[0.3em] uppercase text-[#d4a017]">Finance · Super Admin</div>
          <h1 className="text-4xl sm:text-5xl font-semibold mt-1">Archived Funds</h1>
          <p className="text-white/60 mt-2 text-sm">Money left in a resident's buckets when they were archived. Redirect it to program fees or administrative cost. Unarchiving a resident returns anything still held.</p>
        </div>
        {d && <div className="flex gap-6 text-sm"><span data-testid="archived-funds-held">Held <b className="text-emerald-300">{money(d.held_total)}</b></span><span data-testid="archived-funds-owed">Owed by archived residents <b className="text-red-300">{money(d.owed_total)}</b></span></div>}
        <div className="flex flex-wrap items-center gap-2">
          {STATUSES.map(([k, l]) => <button key={k} type="button" onClick={() => setStatus(k)} data-testid={`archived-funds-status-${k}`} aria-pressed={status === k}
            className={`px-3 py-1 rounded-full border font-mono text-[10px] tracking-[0.18em] uppercase ${status === k ? "border-[#d4a017] text-[#d4a017] bg-[#d4a017]/10" : "border-white/10 text-white/50"}`}>{l}</button>)}
          {sel.length > 0 && status === "held" && <>
            <select value={to} onChange={(e) => setTo(e.target.value)} data-testid="archived-funds-target" className="ml-auto bg-black/40 border border-white/10 text-sm px-2 py-1.5 rounded-sm">
              {Object.entries(d.targets).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <button type="button" onClick={go} data-testid="archived-funds-redirect" className="px-3 py-1.5 border border-[#d4a017] text-[#d4a017] font-mono text-[10px] tracking-[0.18em] uppercase rounded-sm hover:bg-[#d4a017]/10">Move {sel.length}</button>
          </>}
        </div>
        {status === "held" && rows.length > 0 && (
          <label className="inline-flex items-center gap-2 text-xs text-white/60"><input type="checkbox" data-testid="archived-funds-select-all" checked={rows.every((f) => sel.includes(f.id))}
            onChange={() => setSel(rows.every((f) => sel.includes(f.id)) ? [] : rows.map((f) => f.id))} /> Select all</label>
        )}
        <ul className="border border-white/10 rounded-sm divide-y divide-white/5">
          {rows.map((f) => (
            <li key={f.id} data-testid={`archived-fund-${f.id}`} className="flex items-center gap-3 px-3 py-2.5 text-sm">
              {status === "held" && <input type="checkbox" checked={sel.includes(f.id)} onChange={() => setSel((s) => (s.includes(f.id) ? s.filter((x) => x !== f.id) : [...s, f.id]))} data-testid={`archived-fund-check-${f.id}`} />}
              <span className="flex-1">{f.resident_name || f.resident_id} <span className="text-white/50">· {BUCKET_LABEL[f.bucket] || f.bucket}</span></span>
              {f.redirected_to && <span className="text-xs text-white/50">→ {d.targets[f.redirected_to]}</span>}
              <span className={`font-mono ${f.amount < 0 ? "text-red-300" : "text-emerald-300"}`}>{money(f.amount)}</span>
              <span className="font-mono text-[10px] text-white/40">{String(f.created_at).slice(0, 10)}</span>
            </li>
          ))}
          {!rows.length && <li className="p-8 text-center text-white/50 text-sm" data-testid="archived-funds-empty">Nothing here.</li>}
        </ul>
      </div>
    </main>
  );
}
