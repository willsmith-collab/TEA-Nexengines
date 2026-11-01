import React, { useState } from "react";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { day } from "@/components/nds/windows/finance/flow/TxnCard";

const field = "bg-black/40 border border-white/10 rounded-sm px-2 py-1 text-[11px] text-nex-silver focus:outline-none focus:border-nex-gold/60 [color-scheme:dark]";
const TAG = { auto: ["Invoice-backed · auto", "text-emerald-300"], approval: ["Self-logged · needs approval", "text-yellow-300"], unclear: ["Unclear · no paycheck match", "text-red-300"], same: ["Already on its week", "text-nex-muted"], deferred: ["Paycheck week is deferred · stays on its posted week", "text-sky-200"] };
const COLS = [["cm_paid", "PACT Fee settled"], ["rent_paid", "Rent settled"], ["loc_paid", "LOC paid"], ["week_cm_owed", "PACT Fee short"], ["week_rent_owed", "Rent short"], ["loc_balance", "Balance"]];

function Unclear({ rid, x, weeks, onDone }) {
  const [wk, setWk] = useState(x.to_week);
  const [note, setNote] = useState("");
  const go = async () => {
    try { onDone(await finApi.post(`/flow/placement/${rid}/resolve`, { row_id: x.row_id, to_week: wk, note })); toast.success("Placed"); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't place it"); }
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5 pl-5" data-testid={`placement-fix-${x.row_id}`}>
      <span className="text-nex-muted">Fix it with me · paid from week</span>
      <select value={wk} onChange={(e) => setWk(e.target.value)} className={field} data-testid={`placement-fix-week-${x.row_id}`}>{weeks.map((w) => <option key={w.week_ending} value={w.week_ending}>{day(w.week_ending)}</option>)}</select>
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why (5+ letters)" className={field} data-testid={`placement-fix-note-${x.row_id}`} />
      <button type="button" onClick={go} disabled={note.trim().length < 5} className="text-nex-gold disabled:opacity-40" data-testid={`placement-fix-save-${x.row_id}`}>Place</button>
    </div>
  );
}

/** Super admin: place old-site statement Rent / PACT Fee lines on the week of the paycheck that paid them. Dry run first. */
export function PlacementPanel({ rid, weeks, onDone }) {
  const sa = useIsSuper();
  const [d, setD] = useState(null);
  const [pick, setPick] = useState(new Set());
  const [busy, setBusy] = useState(false);
  if (!sa) return null;
  const load = async (p) => {
    setBusy(true);
    try {
      const r = await finApi.get(`/flow/placement/${rid}`, p ? { pick: [...p].join(",") } : undefined);
      setD(r); if (!p) setPick(new Set(r.rows.filter((x) => x.status === "auto" && !x.placed).map((x) => x.row_id)));
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't check placement"); } finally { setBusy(false); }
  };
  const flip = (id) => { const n = new Set(pick); n.has(id) ? n.delete(id) : n.add(id); setPick(n); load(n); };
  const approve = async () => {
    setBusy(true);
    try { setD(await finApi.post(`/flow/placement/${rid}/approve`, { row_ids: [...pick] })); setPick(new Set()); toast.success("Placements saved"); onDone(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); } finally { setBusy(false); }
  };
  if (!d) return <button type="button" onClick={() => load()} disabled={busy} data-testid="placement-open" className="text-[11px] font-mono uppercase tracking-[0.14em] text-nex-gold">{busy ? "Checking…" : "Paycheck placement · dry run"}</button>;
  const open = d.rows.filter((x) => !["same", "deferred"].includes(x.status) && !x.placed);
  return (
    <div className="p-3 border border-nex-gold/30 rounded-sm space-y-2 text-[11px]" data-testid="placement-panel">
      <div className="flex items-center gap-2"><span className="text-nex-silver">Paycheck placement · dry run (nothing saved until Approve)</span>{busy && <Loader2 className="h-3 w-3 animate-spin" />}
        <button type="button" onClick={() => setD(null)} className="ml-auto text-nex-muted" data-testid="placement-close">Close</button></div>
      {!open.length && <p className="text-emerald-300" data-testid="placement-none">Every statement line already sits on its paycheck's week.</p>}
      {open.map((x) => (
        <div key={x.row_id} className="space-y-1" data-testid={`placement-row-${x.row_id}`}>
          <label className="flex flex-wrap items-center gap-2">
            <input type="checkbox" disabled={x.status === "unclear"} checked={pick.has(x.row_id)} onChange={() => flip(x.row_id)} className="accent-amber-400" data-testid={`placement-pick-${x.row_id}`} />
            <span className="font-mono">{x.kind === "rent" ? "Rent" : "PACT Fee"} {money(x.amount)}</span><span className="text-nex-muted">#{x.reference || "—"} · {day(x.from_week)} → {day(x.to_week)}</span>
            <span className={TAG[x.status][1]}>{TAG[x.status][0]}</span></label>
          {x.status === "unclear" && <Unclear rid={rid} x={x} weeks={weeks} onDone={(r) => { setD(r); onDone(); }} />}
        </div>))}
      {d.weeks.length > 0 && <div className="space-y-0.5 border-t border-white/5 pt-1" data-testid="placement-weeks">{d.weeks.map((w) => (
        <div key={w.week} data-testid={`placement-week-${w.week}`}><span className="text-nex-silver">{day(w.week)}</span> · <span className="text-nex-muted">{COLS.filter(([k]) => w.before?.[k] !== w.after?.[k]).map(([k, l]) => `${l} ${money(w.before?.[k] || 0)} → ${money(w.after?.[k] || 0)}`).join(" · ")}</span></div>))}</div>}
      <div className="text-nex-muted" data-testid="placement-totals">Full-stay totals {JSON.stringify(d.totals.before) === JSON.stringify(d.totals.after) ? "unchanged" : "WOULD CHANGE"} · LOC {money(d.totals.after.line_of_credit)} · Rent behind {money(d.totals.after.rent_behind)} · PACT Fee behind {money(d.totals.after.cm_behind)}</div>
      {open.length > 0 && <button type="button" onClick={approve} disabled={busy} data-testid="placement-approve" className="px-3 py-1.5 border border-nex-gold/60 text-nex-gold rounded-sm disabled:opacity-40">Approve ticked · unticked go to Problems Inbox</button>}
    </div>
  );
}
