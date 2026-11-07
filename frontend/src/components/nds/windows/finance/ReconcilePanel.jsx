import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { CheckCircle2, Loader2, Scale, Sparkles } from "lucide-react";
import { finApi, finErr, money } from "@/lib/financeApi";
import { PaycheckRow } from "@/components/nds/windows/finance/PaychecksTab";
import StaffLogPaycheck from "@/components/nds/windows/session/StaffLogPaycheck";

const Sec = ({ title, children, testid }) => (
  <div className="space-y-1.5" data-testid={testid}><div className="font-mono text-[9px] uppercase tracking-[0.18em] text-yellow-200/80">{title}</div>{children}</div>
);

/** Reconcile with me: live old-portal comparison, and every fix that applies, on one panel. Shows nothing once it all matches to $0.00. */
export default function ReconcilePanel({ residentId, onChanged }) {
  const [d, setD] = useState(null);
  const [steps, setSteps] = useState(null);
  const [busy, setBusy] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const load = () => finApi.get(`/residents/${residentId}/reconcile`).then(setD).catch(() => setD({ has_legacy: false }));
  useEffect(() => { load(); }, [residentId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d?.has_legacy || d.matches) return null;
  const gross = d.rows.find((r) => r.key === "gross")?.diff || 0;
  const changed = () => { load(); setSteps(null); onChanged?.(); };
  const walk = async () => {
    setBusy(true);
    try { setSteps((await finApi.post(`/residents/${residentId}/reconcile/explain`)).steps); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="reconcile-panel" className="border border-yellow-400/40 bg-yellow-400/[0.04] p-3 space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <Scale className="h-4 w-4 text-yellow-200" />
        <span className="text-sm text-yellow-100">Old portal doesn't match yet</span>
        <button type="button" disabled={busy} onClick={walk} data-testid="reconcile-walk" className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 border border-sky-400/50 text-sky-200 font-mono text-[9px] uppercase tracking-[0.14em] rounded-sm">
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />} Walk me through it</button>
      </div>
      <table className="w-full text-left" data-testid="reconcile-table">
        <thead><tr className="text-nex-muted"><th className="font-normal">Item</th><th className="font-normal text-right">Old portal</th><th className="font-normal text-right">Now</th><th className="font-normal text-right">Difference</th></tr></thead>
        <tbody>{d.rows.map((r) => (
          <tr key={r.key} data-testid={`reconcile-row-${r.key}`} className="border-t border-white/5">
            <td className="py-1 text-nex-silver">{r.label}</td><td className="text-right font-mono">{money(r.old)}</td><td className="text-right font-mono">{money(r.now)}</td>
            <td className={`text-right font-mono ${r.diff ? "text-yellow-300" : "text-emerald-300"}`}>{r.diff ? `${r.diff > 0 ? "+" : ""}${money(r.diff)}` : <CheckCircle2 className="h-3.5 w-3.5 inline" />}</td>
          </tr>))}</tbody>
      </table>
      <p className="text-nex-muted">Compares paychecks and balances as of the old-portal snapshot ({d.snapshot_at}){d.after_snapshot ? `; ${d.after_snapshot} newer paycheck(s) are left out` : ""}. Every line must reach $0.00.</p>
      {d.week_fixes?.length > 0 && <Sec title={`Week fixes by staff · ${d.week_fixes.length} (moves between weeks don't change these totals)`} testid="reconcile-week-fixes">
        <ul className="space-y-1 text-[11px] text-nex-muted">{d.week_fixes.map((x) => <li key={x.id} data-testid={`reconcile-week-fix-${x.id}`}>
          {x.at?.slice(0, 10)} · {x.by?.name || x.by?.email} · {x.action === "move" ? `moved ${money(x.rent)} rent / ${money(x.cm)} PACT Fee ${x.source_week} → ${x.target_week}` : `${x.action === "waive" ? "cleared" : "re-opened"} ${(x.kinds || []).join(" + ")} · ${x.week}`} · “{x.note}”</li>)}</ul></Sec>}
      {steps && <ol data-testid="reconcile-steps" className="list-decimal pl-5 space-y-1 text-sm text-sky-100 bg-sky-400/5 border border-sky-400/30 p-2 rounded-sm">{steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}
      {d.duplicates.length > 0 && <Sec title={`Likely duplicates · ${d.duplicates.length} — void the extra copy`} testid="reconcile-dupes">
        <ul className="divide-y divide-white/10">{d.duplicates.map((x) => <PaycheckRow key={x.extra.id} pc={x.extra} onChanged={changed} inCampus />)}</ul></Sec>}
      {d.pending.length > 0 && <Sec title={`Waiting for verification · ${d.pending.length}`} testid="reconcile-pending">
        <ul className="divide-y divide-white/10">{d.pending.map((p) => <PaycheckRow key={p.id} pc={p} onChanged={changed} inCampus />)}</ul></Sec>}
      {gross < 0 && <Sec title={`Gross is ${money(-gross)} short — add the missing paycheck(s) in Paycheck Intake`} testid="reconcile-missing">
        <p className="text-[11px] text-nex-muted">Paychecks are logged only from the Paycheck Intake card. Go back to the week there and log it.</p></Sec>}
      <Sec title={`Paychecks in the comparison · ${d.count} — edit a split if rent or PACT Fee is off`} testid="reconcile-all">
        <button type="button" onClick={() => setShowAll(!showAll)} data-testid="reconcile-all-toggle" className="text-nex-silver underline underline-offset-2">{showAll ? "Hide" : "Show"} paychecks</button>
        {showAll && <ul className="divide-y divide-white/10">{d.paychecks.map((p) => <PaycheckRow key={p.id} pc={p} onChanged={changed} inCampus />)}</ul>}
      </Sec>
    </div>
  );
}
