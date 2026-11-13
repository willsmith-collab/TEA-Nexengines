import React, { useState } from "react";
import { CalendarClock } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { useAuth } from "@/lib/auth";
import { isPmc } from "@/lib/docApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";
import { fridays } from "@/components/nds/windows/finance/flow/WeekPick";

const lbl = (s) => new Date(`${s}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

function MoveOne({ i, w, onDone }) {
  const [open, setOpen] = useState(false);
  const [wk, setWk] = useState("");
  const AUTO = "auto";
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const opts = fridays().filter((d) => d !== w.week_ending && d >= "2026-10-02");
  const save = async () => {
    setBusy(true);
    try { await finApi.post(`/invoice-week/${i.id}`, { week: wk === AUTO ? null : wk, note }); toast.success(wk === AUTO ? `Invoice #${i.number} is back on its automatic week` : `Invoice #${i.number} now counts in week ending ${lbl(wk)}`); setOpen(false); onDone?.(); } catch (e) { toast.error(finErr(e)); }
    setBusy(false);
  };
  if (!open) return <button type="button" onClick={() => setOpen(true)} data-testid={`flow-duesr-invweek-open-${i.id}`} className="text-[10px] font-mono text-nex-gold hover:underline inline-flex items-center gap-1"><CalendarClock className="h-3 w-3" />Move #{i.number} to another week</button>;
  return (
    <div className="flex flex-wrap items-center gap-2 border border-white/10 rounded-sm p-2" data-testid={`flow-duesr-invweek-${i.id}`}>
      <span className="text-[11px] text-nex-muted">#{i.number} counts in</span>
      <select value={wk} onChange={(e) => setWk(e.target.value)} data-testid={`flow-duesr-invweek-pick-${i.id}`} className={`${field} py-1 text-xs`}>
        <option value="">Pick a week…</option><option value={AUTO}>Back to automatic week (Friday after the work week)</option>{opts.map((d) => <option key={d} value={d}>Week ending {lbl(d)}</option>)}
      </select>
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required)" data-testid={`flow-duesr-invweek-note-${i.id}`} className={`${field} py-1 text-xs flex-1 min-w-[140px]`} />
      <button type="button" disabled={busy || !wk || (note.replace(/[^A-Za-z]/g, "").length < 5)} onClick={save} data-testid={`flow-duesr-invweek-save-${i.id}`} className={btnGold}>{busy ? "Moving…" : "Move"}</button>
      <button type="button" onClick={() => setOpen(false)} className="text-[10px] text-nex-muted hover:text-white">Cancel</button>
    </div>
  );
}

/** Super admin / PMC: put an employer invoice (and its paycheck) on a different Friday — e.g. two overlapping work weeks on one week. */
export function InvoiceWeek({ w, onDone }) {
  const { user } = useAuth();
  const inv = [...new Map((w.invoices || []).filter((i) => i.id).map((i) => [i.id, i])).values()];
  if (!isPmc(user) || !inv.length || w.old_portal) return null;
  return <div className="flex flex-wrap gap-x-4 gap-y-1" data-testid={`flow-duesr-invweek-list-${w.week_ending}`}>{inv.map((i) => <MoveOne key={i.id} i={i} w={w} onDone={onDone} />)}</div>;
}
