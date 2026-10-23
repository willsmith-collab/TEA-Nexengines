import React, { useState } from "react";
import { Plus, X } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnGreen } from "@/components/nds/windows/finance/parts";

const even = (total, n) => Array.from({ length: n }, (_, i) => (i < n - 1 ? Math.floor((total / n) * 100) / 100 : Math.round((total - Math.floor((total / n) * 100) / 100 * (n - 1)) * 100) / 100));

/** Add a PDF line that names nobody we know, or several residents: pick who, and how much each. */
export function SplitAdd({ it, sid, residents, onDone, onCancel }) {
  const total = it.type === "paycheck" ? it.pdf.gross : it.pdf.amount;
  const start = it.suggest?.length ? it.suggest.map((x) => x.resident_id) : [""];
  const fromReport = it.suggest?.length > 0 && it.suggest.every((x) => x.amount != null);
  const [rows, setRows] = useState(() => { const a = even(total, start.length); return start.map((r, i) => ({ rid: r, amount: String(fromReport ? it.suggest[i].amount : a[i]) })); });
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const opts = residents.filter((x) => !/^test/i.test(x.name) && x.name.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => (a.status === "active" ? 0 : 1) - (b.status === "active" ? 0 : 1) || a.name.localeCompare(b.name));
  const sum = Math.round(rows.reduce((t, r) => t + (parseFloat(r.amount) || 0), 0) * 100) / 100;
  const gap = Math.round((total - sum) * 100) / 100;
  const set = (i, k, v) => setRows((p) => p.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const spread = (list) => { const a = even(total, list.length); return list.map((r, i) => ({ ...r, amount: String(a[i]) })); };
  const save = async () => {
    setBusy(true);
    try {
      await finApi.post(`/statements/${sid}/act`, { key: it.key, action: "add", allocations: rows.map((r) => ({ resident_id: r.rid, amount: parseFloat(r.amount) })) });
      toast.success(rows.length > 1 ? `Added · split between ${rows.length} residents` : "Added from the PDF");
      onDone();
    } catch (e) { toast.error(finErr(e)); setBusy(false); }
  };
  const ok = !gap && rows.every((r) => r.rid && parseFloat(r.amount) > 0) && new Set(rows.map((r) => r.rid)).size === rows.length;
  return (
    <div data-testid={`stmt-split-${it.key}`} className="w-full p-3 rounded-md border border-emerald-400/30 bg-emerald-500/[0.04] space-y-2">
      {fromReport && <div className="text-[11px] text-emerald-200" data-testid="stmt-split-source">Each resident's amount is from the {it.suggest[0].source}</div>}
      <div className="text-[11px] text-nex-silver">Who does this {money(total)} belong to?{it.type === "paycheck" ? " Rent, case mgmt and payout split in the same shares." : ""}</div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search residents…" data-testid="stmt-split-search" className="w-full bg-[#0b0d12] border border-white/15 rounded-sm px-2 py-1.5 text-xs text-nex-silver" />
      {rows.map((r, i) => (
        <div key={i} className="flex items-center gap-2">
          <select value={r.rid} onChange={(e) => set(i, "rid", e.target.value)} data-testid={`stmt-split-resident-${i}`} className="flex-1 min-w-0 bg-[#0b0d12] border border-white/15 rounded-sm px-2 py-1.5 text-xs text-nex-silver">
            <option value="">Pick a resident…</option>
            {r.rid && !opts.some((x) => x.id === r.rid) && <option value={r.rid}>{residents.find((x) => x.id === r.rid)?.name}</option>}
            {opts.map((x) => <option key={x.id} value={x.id}>{x.name}{x.status && x.status !== "active" ? ` (${x.status})` : ""}</option>)}
          </select>
          <input type="number" step="0.01" value={r.amount} onChange={(e) => set(i, "amount", e.target.value)} data-testid={`stmt-split-amount-${i}`} className="w-28 bg-[#0b0d12] border border-white/15 rounded-sm px-2 py-1.5 text-xs font-mono text-nex-silver" />
          {rows.length > 1 && <button type="button" onClick={() => setRows((p) => spread(p.filter((_, j) => j !== i)))} data-testid={`stmt-split-remove-${i}`} className="text-nex-muted hover:text-red-300"><X className="h-3.5 w-3.5" /></button>}
        </div>))}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => setRows((p) => spread([...p, { rid: "", amount: "0" }]))} data-testid="stmt-split-add-row" className="text-[11px] text-nex-gold hover:underline inline-flex items-center gap-1"><Plus className="h-3 w-3" />Add a resident</button>
        <button type="button" onClick={() => setRows(spread)} data-testid="stmt-split-even" className="text-[11px] text-nex-gold hover:underline">Split evenly</button>
        <span className={`ml-auto text-[11px] font-mono ${gap ? "text-orange-200" : "text-emerald-300"}`} data-testid="stmt-split-gap">{gap ? `${money(Math.abs(gap))} ${gap > 0 ? "left to assign" : "too much"}` : "Adds up"}</span>
      </div>
      <div className="flex gap-2">
        <button type="button" disabled={busy || !ok} onClick={save} data-testid="stmt-split-save" className={`${btnGreen} inline-flex items-center gap-1`}><Plus className="h-3 w-3" />Add to app</button>
        <button type="button" onClick={onCancel} data-testid="stmt-split-cancel" className={btnGold}>Cancel</button>
      </div>
    </div>
  );
}
