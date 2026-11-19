import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Gavel, Loader2 } from "lucide-react";
import { lpApi } from "./lpApi";

const money = (n) => `$${Number(n || 0).toFixed(2)}`;

export function useCompliance(token) {
  const [d, setD] = useState(null);
  const load = useCallback(() => { lpApi(token).get("/portal/resident/compliance").then(setD).catch(() => setD({ home: [], more: [], banner: null })); }, [token]);
  useEffect(() => { load(); }, [load]);
  return [d, setD];
}

const Fixes = ({ w }) => (<>
  <ul className="space-y-2">{w.red.map((x) => (
    <li key={x.key} data-testid={`compliance-red-${w.id}-${x.key}`} className="rounded-lg border border-red-400/30 bg-red-500/[0.06] p-3">
      <span className="block text-sm font-semibold text-red-200">{x.label}</span><span className="text-sm text-white/80">{x.fix}</span></li>))}</ul>
  {w.green.length > 0 && <p className="text-sm text-emerald-300" data-testid={`compliance-green-${w.id}`}><CheckCircle2 className="inline h-4 w-4 mr-1 -mt-0.5" />Doing well: {w.green.join(", ")}. Keep it up!</p>}
  <p className="text-sm text-white/70">Not fixing an item by <b className="text-white">{w.deadline_label}</b> may result in an NCN (Non Compliance Notice) for each infraction, with a {money(w.fee_each)} filing fee per infraction (up to {money(w.max_total)}) added to your line of credit. Questions? Talk to your case manager.</p>
</>);

function AckPill({ onAck, testid, label = "I acknowledge" }) {
  const [busy, setBusy] = useState(false);
  return (
    <button type="button" disabled={busy} data-testid={testid} onClick={async () => { setBusy(true); try { await onAck(); } finally { setBusy(false); } }}
      className="inline-flex items-center gap-2 rounded-full bg-[#d4a017] px-5 py-2 text-sm font-semibold text-black hover:brightness-110 disabled:opacity-50 transition">
      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />} {label}</button>
  );
}

function WarningCard({ w, onAck }) {
  return (
    <article data-testid={`compliance-notice-${w.id}`} className="rounded-xl border border-red-400/50 bg-red-500/[0.07] p-5 space-y-3">
      <div className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-red-300"><AlertTriangle className="h-4 w-4" /> Compliance Notice</div>
      <h2 className="text-xl font-semibold">Fix these by {w.deadline_label}</h2>
      <Fixes w={w} />
      {onAck && <AckPill onAck={onAck} testid={`compliance-ack-${w.id}`} />}
    </article>
  );
}

function NcnCard({ w, onAck }) {
  return (
    <article data-testid={`compliance-ncn-${w.id}`} className="rounded-xl border border-red-500/60 bg-red-600/[0.1] p-5 space-y-3">
      <div className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-red-300"><Gavel className="h-4 w-4" /> NCN · Non Compliance Notice</div>
      <h2 className="text-xl font-semibold">Your deadline of {w.deadline_label} has passed</h2>
      <p className="text-sm text-white/80">{w.ncn.charged.length} item{w.ncn.charged.length === 1 ? " was" : "s were"} not fixed:</p>
      <ul className="space-y-1.5">{w.ncn.charged.map((x) => <li key={x.key} className="text-sm"><b className="text-red-200">{x.label}</b> · {money(w.fee_each)} filing fee</li>)}</ul>
      <p className="text-base font-semibold" data-testid={`compliance-ncn-total-${w.id}`}>{money(w.ncn.total)} has been added to your line of credit.</p>
      <p className="text-sm text-white/60">Talk to your case manager to get back on track.</p>
      <AckPill onAck={onAck} testid={`compliance-ncn-ack-${w.id}`} />
    </article>
  );
}

/** Home: notices waiting for acknowledgement, then the red deadline reminder banner. */
export function ComplianceHome({ token, onOpenMore }) {
  const [d, setD] = useCompliance(token);
  const [err, setErr] = useState(null);
  if (!d) return null;
  const ack = (w, kind) => { setErr(null); return lpApi(token).post(`/portal/resident/compliance/${w.id}/ack?kind=${kind}`).then(setD)
    .catch((e) => setErr(e?.response?.data?.detail || "Couldn't save that. Please try again.")); };
  return (
    <div className="space-y-4" data-testid="compliance-home">
      {err && <p data-testid="compliance-ack-error" className="text-sm text-red-300">{String(err)}</p>}
      {d.banner && (
        <button type="button" onClick={onOpenMore} data-testid="compliance-banner" className="w-full flex items-center gap-3 rounded-xl border border-red-500/70 bg-red-600/15 p-4 text-left">
          <AlertTriangle className="h-6 w-6 shrink-0 text-red-300" />
          <span><span className="block font-semibold text-red-100">Compliance deadline: {d.banner.deadline_label}</span>
            <span className="text-xs text-white/70">{d.banner.count} item{d.banner.count === 1 ? "" : "s"} to fix · tap to review. You can keep using every part of your portal.</span></span>
        </button>)}
      {d.home.map((w) => (w.ncn && !w.ncn.acknowledged_at
        ? <NcnCard key={`n-${w.id}`} w={w} onAck={() => ack(w, "ncn")} />
        : <WarningCard key={w.id} w={w} onAck={() => ack(w, "warning")} />))}
    </div>
  );
}

/** More tab: acknowledged notices whose deadline is still ahead. */
export function ComplianceMore({ token }) {
  const [d] = useCompliance(token);
  if (!d?.more?.length) return null;
  return (
    <section data-testid="compliance-more" className="space-y-3">
      <h2 className="text-xs uppercase tracking-[0.3em] text-red-300">Compliance notices</h2>
      {d.more.map((w) => <WarningCard key={w.id} w={w} />)}
    </section>
  );
}
