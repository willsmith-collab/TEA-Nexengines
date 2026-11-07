import React, { useRef, useState } from "react";
import { Wrench } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { money } from "@/lib/financeApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { day } from "@/components/nds/windows/finance/flow/TxnCard";
import { BUCKETS } from "@/components/nds/windows/finance/flow/BucketPreview";
import { FixMoves } from "@/components/nds/windows/finance/flow/FixMoves";
import StaffLogPaycheck from "@/components/nds/windows/session/StaffLogPaycheck";
import { LOCK_FIELDS, LockWeek } from "@/components/nds/windows/finance/flow/LockWeek";
const LOCK_NAME = Object.fromEntries(LOCK_FIELDS);

const field = "bg-black/40 border border-white/10 rounded-sm px-2 py-1.5 text-xs text-nex-silver focus:outline-none focus:border-nex-gold/60 [color-scheme:dark]";

function WeekSummary({ x }) {
  if (!x) return null;
  const both = x.rent_deferred && x.cm_deferred;
  return (
    <div className="space-y-1.5 text-xs">
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-nex-muted" data-testid="fixw-summary">
        <span>Rent short <span className="font-mono text-nex-silver">{money(x.week_rent_owed || 0)}</span></span>
        <span>PACT Fee short <span className="font-mono text-nex-silver">{money(x.week_cm_owed || 0)}</span></span>
        <span>LOC owed <span className="font-mono text-nex-silver">{money(x.loc_owed || 0)}</span></span>
        <span>Paycheck logged <span className="font-mono text-nex-silver">{money(x.paycheck_logged || 0)}</span></span></div>
      {(x.rent_deferred || x.cm_deferred) && <p className="text-sky-200" data-testid="fixw-deferred-note">{both ? "This week is deferred — nothing is owed." : `${x.rent_deferred ? "Rent" : "PACT Fee"} is deferred this week — not owed.`}</p>}
      {x.paycheck_logged > 0 && <p className="text-yellow-300" data-testid="fixw-already-logged">A paycheck of {money(x.paycheck_logged)} is already logged for this week. Add another or skip.</p>}
    </div>
  );
}

/** Super admin 'Fix this week': step 1 logs a paycheck for the picked week (normal waterfall), step 2 moves money. */
export function FixWeek({ rid, w, weeks, name, onDone, label = "Fix this week", first = "pay", testid }) {
  const sa = useIsSuper();
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState("pay");
  const [wk, setWk] = useState(w.week_ending);
  const saved = useRef(false);
  if (!sa || !w.due || first !== "move") return null;  // paychecks and week fixes live in Paycheck Intake; only Move money stays here
  const x = weeks.find((y) => y.week_ending === wk);
  const refresh = () => { onDone?.(); window.dispatchEvent(new CustomEvent("fin:money-changed")); window.dispatchEvent(new CustomEvent("fin:paycheck-logged")); };
  const close = () => { setOpen(false); if (saved.current) refresh(); saved.current = false; };
  const start = () => { setWk(w.week_ending); setStep(w.locked && first === "pay" ? "lock" : first); saved.current = false; setOpen(true); };
  const big = !!testid;
  return (
    <>
      <button type="button" onClick={start} data-testid={testid || `flow-duesr-fix-${w.week_ending}`} className={big ? "inline-flex items-center gap-1.5 px-3 py-1.5 border border-nex-gold/60 text-nex-gold rounded-sm text-[11px] font-mono uppercase tracking-[0.12em]" : "inline-flex items-center gap-1 text-[11px] text-nex-muted hover:text-nex-gold"}><Wrench className="h-3 w-3" />{label}</button>
      <Dialog open={open} onOpenChange={(v) => !v && close()}>
        <DialogContent className="bg-[#0b0f1f] border-white/10 text-nex-silver max-w-xl max-h-[90vh] overflow-y-auto" data-testid="flow-fixweek-dialog">
          <DialogHeader><DialogTitle className="font-serif text-nex-silver">{step === "lock" ? "Correct this week · locked" : step === "pay" ? "Step 1 · Log paycheck" : "Step 2 · Move money"}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-nex-silver" data-testid="fixw-resident">{name}</span><span className="text-nex-muted">·</span>
              {step === "pay" || step === "lock" || first === "move" ? <select value={wk} onChange={(e) => setWk(e.target.value)} data-testid="fixw-week" className={field}>
                {weeks.filter((y) => y.due).map((y) => <option key={y.week_ending} value={y.week_ending}>{`Week ending ${day(y.week_ending)}`}</option>)}</select>
                : <span data-testid="fixw-week-label">Week ending {day(wk)}</span>}
            </div>
            {step === "lock" ? (x && <LockWeek key={wk} rid={rid} x={x} onCancel={close} onDone={() => { saved.current = true; close(); }} />)
              : x?.locked ? <p className="text-xs text-amber-200" data-testid="fixw-locked-note">This week was manually corrected and is locked. <button type="button" onClick={() => setStep("lock")} className="underline" data-testid="fixw-goto-lock">Correct it again</button> or unlock it on the week row.</p>
              : step === "pay" ? <>
              <WeekSummary x={x} />
              <StaffLogPaycheck key={wk} residentId={rid} week={wk} startOpen label="Log paycheck" where="from Fix this week" onCancel={close}
                onSaved={() => { saved.current = true; setStep("move"); }} />
              <div className="flex flex-wrap gap-4">
                <button type="button" onClick={() => setStep("move")} data-testid="fixw-skip-paycheck" className="text-[11px] text-nex-muted hover:text-nex-gold underline">No paycheck this week, just move money</button>
                <button type="button" onClick={() => setStep("lock")} data-testid="fixw-open-lock" className="text-[11px] text-nex-gold hover:underline">Type the correct numbers and lock this week</button></div>
            </> : <>
              {(x?.rent_deferred || x?.cm_deferred) && <p className="text-xs text-sky-200" data-testid="fixw-deferred-note-2">{x.rent_deferred && x.cm_deferred ? "This week is deferred — nothing is owed." : `${x.rent_deferred ? "Rent" : "PACT Fee"} is deferred this week — not owed.`}</p>}
              <FixMoves rid={rid} week={wk} onSkip={close} onDone={() => { saved.current = true; close(); }} />
            </>}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

const NAMES = Object.fromEntries(BUCKETS);
const what = (x) => (x.action === "lock" ? `Corrected & locked · ${Object.entries(x.values || {}).filter(([k, v]) => Math.abs(v - (x.was?.[k] || 0)) >= 0.005).map(([k, v]) => `${LOCK_NAME[k]} ${money(x.was?.[k] || 0)} → ${money(v)}`).join(" · ") || "numbers confirmed"}`
  : x.action === "unlock" ? "Unlocked · back to automatic numbers"
  : x.action === "revert" ? x.what || "Reverted" : x.action === "adjust" ? `Typed ${x.field.replace(/_/g, " ")} ${money(x.was)} → ${money(x.target)}` : x.action === "bucket" ? `Moved ${money(x.amount)} ${NAMES[x.from_bucket]} → ${NAMES[x.to_bucket]}` : x.action === "move" ? `Moved ${money(x.rent)} rent / ${money(x.cm)} PACT Fee from ${day(x.source_week)} to ${day(x.target_week)}${x.undeferred?.length ? " · settled the deferral" : ""}`
  : `${x.action === "waive" ? "Cleared (waived)" : "Re-opened"} ${(x.kinds || []).map((k) => (k === "rent" ? "rent" : "case mgmt")).join(" + ")}`);

/** The change log on one week row: who, when, what it was, what it is now. */
export function FixLog({ w }) {
  if (!w.fixes?.length) return null;
  return (
    <div className="pt-1 border-t border-white/5 space-y-1" data-testid={`flow-duesr-fixlog-${w.week_ending}`}>
      {w.fixes.map((x) => {
        const b = x.before?.weeks?.[w.week_ending]; const a = x.after?.weeks?.[w.week_ending];
        return <div key={x.id} className="text-[10px] text-nex-muted leading-snug" data-testid={`flow-duesr-fix-entry-${x.id}`}>
          <span className="text-nex-silver">{new Date(x.at).toLocaleString()} · {x.by?.name || x.by?.email}</span> · {what(x)} · “{x.note}”{x.undone && <span className="text-amber-200"> · reverted</span>}
          {b && a && <span className="block">Was rent {money(b.rent_paid)} / PACT Fee {money(b.cm_paid)}{b.rent_deferred || b.cm_deferred ? " (deferred)" : ""} → now rent {money(a.rent_paid)} / PACT Fee {money(a.cm_paid)}{a.rent_waived || a.cm_waived ? " (waived)" : a.rent_deferred || a.cm_deferred ? " (deferred)" : ""}</span>}
        </div>;
      })}
    </div>
  );
}
