import React, { useState } from "react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";

const NEW = "__new__";
const sel = "bg-black/40 border px-2 py-1 text-xs text-nex-silver max-w-[13rem] rounded-sm";

/** Who pays this resident — any vendor on the Landlord Portal list, or add a new one right here. Picking one marks them Employed. */
export function EmployerPick({ resident: r, vendors, onSaved, onVendorAdded, needed }) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (id) => {
    setBusy(true);
    try { const d = await finApi.patch(`/residents/${r.id}/employer`, { employer_id: id || null }); onSaved(r.id, d); toast.success(d.employer ? `${r.first_name} works for ${d.employer.name}` : "Employer cleared"); }
    catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  const add = async () => {
    setBusy(true);
    try {
      const v = await finApi.post("/vendors", { name: name.trim(), type: "labor", notes: "Added from Paycheck Intake as an employer" });
      onVendorAdded(v); setAdding(false); setName("");
      await save(v.id);
    } catch (e) { toast.error(finErr(e)); setBusy(false); }
  };
  if (adding) return (
    <span className="inline-flex items-center gap-1" data-testid={`fin-paycheck-employer-new-${r.id}`}>
      <input autoFocus value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && name.trim().length >= 2 && add()} placeholder="New employer name"
        data-testid={`fin-paycheck-employer-new-name-${r.id}`} className={`${sel} border-nex-gold/50 w-40`} />
      <button type="button" disabled={busy || name.trim().length < 2} onClick={add} data-testid={`fin-paycheck-employer-new-save-${r.id}`} className="text-[10px] font-mono uppercase tracking-[0.12em] px-2 py-1 border border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10 disabled:opacity-40">{busy ? "Adding…" : "Add"}</button>
      <button type="button" onClick={() => setAdding(false)} className="text-[10px] text-nex-muted hover:text-white">Cancel</button>
    </span>
  );
  const warn = needed || (r.employed && !r.employer);
  return (
    <select value={r.employer?.id || ""} disabled={busy} onChange={(e) => (e.target.value === NEW ? setAdding(true) : save(e.target.value))}
      data-testid={`fin-paycheck-employer-${r.id}`} title={warn ? "Working residents need an employer" : "Employer"}
      className={`${sel} ${warn ? "border-red-400/70 text-red-200" : "border-white/15"}`}>
      <option value="">{warn ? "Pick employer…" : "No employer"}</option>
      {vendors.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      <option value={NEW}>+ Add new employer…</option>
    </select>
  );
}
