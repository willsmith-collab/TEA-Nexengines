import React, { useState } from "react";
import { toast } from "sonner";
import { Wrench } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { finApi, money } from "@/lib/financeApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { day } from "@/components/nds/windows/finance/flow/TxnCard";
import { BUCKETS, BucketPreview } from "@/components/nds/windows/finance/flow/BucketPreview";

const field = "w-full bg-black/40 border border-white/10 rounded-sm px-2 py-1.5 text-xs text-nex-silver focus:outline-none focus:border-nex-gold/60 [color-scheme:dark]";
const letters = (s) => (s.match(/[A-Za-z]/g) || []).length;
const ACTIONS = [["move", "Apply a payment to another week"], ["waive", "Clear a deferral (settled, waived)"], ["reopen", "Re-open a deferral (owed again)"], ["bucket", "Move money between buckets this week"]];

/** Super admin: move a payment between weeks, or clear / re-open a deferral. Note required; logged before/after. */
export function FixWeek({ rid, w, weeks, onDone }) {
  const sa = useIsSuper();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState(false);
  const [pv, setPv] = useState(null);
  if (!sa || !w.due) return null;
  const start = () => {
    const paidHere = w.rent_paid > 0 || w.cm_paid > 0;
    const first = weeks.find((x) => x.rent_paid > 0 || x.cm_paid > 0)?.week_ending || w.week_ending;
    setF({ action: w.rent_deferred || w.cm_deferred ? "waive" : "move", source_week: paidHere ? w.week_ending : first, target_week: paidHere ? "" : w.week_ending, rent: "", cm: "", kinds: [], note: "", from_bucket: "checking", to_bucket: "escrow", amount: "" });
    setPv(null); setOpen(true);
  };
  const kind = (k) => setF((x) => ({ ...x, kinds: x.kinds.includes(k) ? x.kinds.filter((y) => y !== k) : [...x.kinds, k] }));
  const put = (patch) => { setPv(null); setF((x) => ({ ...x, ...patch })); };
  const save = async (preview = false) => {
    if (letters(f.note) < 5) { toast.error("Write a note of at least 5 letters"); return; }
    setBusy(true);
    try {
      const body = f.action === "move" ? { action: "move", source_week: f.source_week, target_week: f.target_week, rent: Number(f.rent) || 0, cm: Number(f.cm) || 0, note: f.note }
        : f.action === "bucket" ? { action: "bucket", week: w.week_ending, from_bucket: f.from_bucket, to_bucket: f.to_bucket, amount: Number(f.amount) || 0, note: f.note, preview }
          : { action: f.action, week: w.week_ending, kinds: f.kinds, note: f.note };
      const data = await finApi.post(`/flow/dues/${rid}/fix`, body);
      if (preview) { setPv(data); return; }
      toast.success(`Saved · ${data.changed_weeks.length} week${data.changed_weeks.length === 1 ? "" : "s"} recalculated`);
      setOpen(false); setPv(null); onDone(data);
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); } finally { setBusy(false); }
  };
  const isB = f?.action === "bucket";
  const due = weeks.filter((x) => x.due).map((x) => x.week_ending);
  const from = weeks.filter((x) => x.rent_paid > 0 || x.cm_paid > 0).map((x) => x.week_ending);
  const can = { bucket: true, move: from.length > 0, waive: (w.rent_deferred && !w.rent_waived) || (w.cm_deferred && !w.cm_waived), reopen: w.rent_deferred || w.cm_deferred };
  return (
    <>
      <button type="button" onClick={start} data-testid={`flow-duesr-fix-${w.week_ending}`} className="inline-flex items-center gap-1 text-[11px] text-nex-gold hover:underline"><Wrench className="h-3 w-3" /> Fix this week</button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="bg-[#0b0f1f] border-white/10 text-nex-silver max-w-md max-h-[90vh] overflow-y-auto" data-testid="flow-fixweek-dialog">
          <DialogHeader><DialogTitle className="font-serif">Fix week ending {day(w.week_ending)}</DialogTitle></DialogHeader>
          {f && <div className="space-y-3 text-xs">
            <div className="space-y-1">{ACTIONS.map(([k, l]) => (
              <label key={k} className={`flex items-center gap-2 ${can[k] ? "cursor-pointer" : "opacity-40"}`}><input type="radio" name="fix-action" disabled={!can[k]} checked={f.action === k} onChange={() => put({ action: k })} data-testid={`flow-fixweek-action-${k}`} className="accent-amber-400" />{l}{!can[k] && !["move", "bucket"].includes(k) ? " · this week isn't deferred" : ""}</label>))}</div>
            {isB ? <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">From<select value={f.from_bucket} onChange={(e) => put({ from_bucket: e.target.value, to_bucket: f.to_bucket === e.target.value ? "" : f.to_bucket })} data-testid="flow-fixweek-from-bucket" className={field}>{BUCKETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
              <label className="space-y-1">To<select value={f.to_bucket} onChange={(e) => put({ to_bucket: e.target.value })} data-testid="flow-fixweek-to-bucket" className={field}><option value="">Pick one</option>{BUCKETS.filter(([k]) => k !== f.from_bucket).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
              <label className="space-y-1 col-span-2">Amount $<input inputMode="decimal" value={f.amount} onChange={(e) => put({ amount: e.target.value })} placeholder="0.00" data-testid="flow-fixweek-amount" className={field} /></label>
              <p className="col-span-2 text-nex-muted">Balanced move dated in this week. Into Rent or Case Management counts as paid this week; out of them, as unpaid.</p>
            </div> : f.action === "move" ? <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">From week<select value={f.source_week} onChange={(e) => setF({ ...f, source_week: e.target.value })} data-testid="flow-fixweek-source" className={field}>{(from.includes(f.source_week) ? from : [f.source_week, ...from]).map((x) => <option key={x} value={x}>{day(x)}</option>)}</select></label>
              <label className="space-y-1">To week<select value={f.target_week} onChange={(e) => setF({ ...f, target_week: e.target.value })} data-testid="flow-fixweek-target" className={field}><option value="">Pick a week</option>{due.filter((x) => x !== f.source_week).map((x) => <option key={x} value={x}>{day(x)}</option>)}</select></label>
              <label className="space-y-1">Rent $<input inputMode="decimal" value={f.rent} onChange={(e) => setF({ ...f, rent: e.target.value })} placeholder="175" data-testid="flow-fixweek-rent" className={field} /></label>
              <label className="space-y-1">Case mgmt $<input inputMode="decimal" value={f.cm} onChange={(e) => setF({ ...f, cm: e.target.value })} placeholder="125" data-testid="flow-fixweek-cm" className={field} /></label>
              <p className="col-span-2 text-nex-muted">If the target week is deferred, the moved money settles it: it becomes owed and paid.</p>
            </div> : <div className="flex gap-4">{[["rent", "Rent"], ["cm", "Case mgmt"]].map(([k, l]) => (
              <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={f.kinds.includes(k)} onChange={() => kind(k)} data-testid={`flow-fixweek-kind-${k}`} className="accent-amber-400" />{l}</label>))}</div>}
            <textarea value={f.note} onChange={(e) => put({ note: e.target.value })} rows={2} placeholder="Why? (at least 5 letters)" data-testid="flow-fixweek-note" className={field} />
            {isB && pv && <BucketPreview p={pv} />}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setOpen(false)} className="px-3 py-1.5 border border-white/15 rounded-sm" data-testid="flow-fixweek-cancel">Cancel</button>
              {isB && <button type="button" onClick={() => save(true)} disabled={busy || !(Number(f.amount) > 0) || !f.to_bucket || letters(f.note) < 5} data-testid="flow-fixweek-preview-btn"
                className="px-3 py-1.5 border border-white/25 rounded-sm disabled:opacity-40">Preview</button>}
              <button type="button" onClick={() => save(false)} disabled={busy || (isB ? !pv : f.action === "move" ? !f.target_week || !(Number(f.rent) > 0 || Number(f.cm) > 0) : !f.kinds.length)} data-testid="flow-fixweek-save"
                className="px-3 py-1.5 border border-nex-gold/60 text-nex-gold rounded-sm disabled:opacity-40">{busy ? "Working…" : isB ? "OK · save move" : "Save fix"}</button>
            </div>
          </div>}
        </DialogContent>
      </Dialog>
    </>
  );
}

const NAMES = Object.fromEntries(BUCKETS);
const what = (x) => (x.action === "bucket" ? `Moved ${money(x.amount)} ${NAMES[x.from_bucket]} → ${NAMES[x.to_bucket]}` : x.action === "move" ? `Moved ${money(x.rent)} rent / ${money(x.cm)} CM from ${day(x.source_week)} to ${day(x.target_week)}${x.undeferred?.length ? " · settled the deferral" : ""}`
  : `${x.action === "waive" ? "Cleared (waived)" : "Re-opened"} ${x.kinds.map((k) => (k === "rent" ? "rent" : "case mgmt")).join(" + ")}`);

/** The change log on one week row: who, when, what it was, what it is now. */
export function FixLog({ w }) {
  if (!w.fixes?.length) return null;
  return (
    <div className="pt-1 border-t border-white/5 space-y-1" data-testid={`flow-duesr-fixlog-${w.week_ending}`}>
      {w.fixes.map((x) => {
        const b = x.before?.weeks?.[w.week_ending]; const a = x.after?.weeks?.[w.week_ending];
        return <div key={x.id} className="text-[10px] text-nex-muted leading-snug" data-testid={`flow-duesr-fix-entry-${x.id}`}>
          <span className="text-nex-silver">{new Date(x.at).toLocaleString()} · {x.by?.name || x.by?.email}</span> · {what(x)} · “{x.note}”
          {b && a && <span className="block">Was rent {money(b.rent_paid)} / CM {money(b.cm_paid)}{b.rent_deferred || b.cm_deferred ? " (deferred)" : ""} → now rent {money(a.rent_paid)} / CM {money(a.cm_paid)}{a.rent_waived || a.cm_waived ? " (waived)" : a.rent_deferred || a.cm_deferred ? " (deferred)" : ""}</span>}
        </div>;
      })}
    </div>
  );
}
