import React, { useEffect, useState } from "react";
import { Eye, EyeOff, Loader2 } from "lucide-react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { reApi, errMsg, fmtDate, fmtDateTime } from "@/lib/residentApi";
import { labelCls } from "./ui";

const HIDE_AFTER = 30;
const WHAT = { viewed_full_ssn: "SSN", viewed_full_dob: "date of birth", viewed_id_photo: "ID photo" };

/** "Date of birth, SSN & ID photo" checkbox holders: confirm → see the full value for 30 seconds. Every reveal is logged server-side. */
function RevealRow({ resident, can, kind, label, masked, has, path, pick, onViewed }) {
  const [ask, setAsk] = useState(false);
  const [full, setFull] = useState(null);
  const [left, setLeft] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  useEffect(() => { setFull(null); }, [resident.id]);
  useEffect(() => {
    if (!full) return undefined;
    if (left <= 0) { setFull(null); return undefined; }
    const t = setTimeout(() => setLeft((x) => x - 1), 1000);
    return () => clearTimeout(t);
  }, [full, left]);
  const reveal = async () => {
    setBusy(true); setErr(null);
    try { const d = await reApi.post(`/residents/${resident.id}/${path}`); setFull(pick(d)); setLeft(HIDE_AFTER); onViewed?.(); }
    catch (e) { setErr(errMsg(e)); }
    finally { setBusy(false); setAsk(false); }
  };
  return (
    <div className="p-3 border border-white/5 rounded-sm bg-white/[0.02]">
      <div className={labelCls}>{label}</div>
      <div className="flex items-center gap-2 flex-wrap">
        <span data-testid={`profile-${kind}`} className="text-nex-silver text-sm font-mono">{full || masked || "—"}</span>
        {can && has && (full ? (
          <button type="button" onClick={() => setFull(null)} data-testid={`${kind}-hide`} className="inline-flex items-center gap-1 text-[11px] text-nex-muted hover:text-white">
            <EyeOff className="h-3 w-3" /> Hide · auto in <span data-testid={`${kind}-countdown`}>{left}</span>s</button>
        ) : (
          <button type="button" onClick={() => setAsk(true)} disabled={busy} data-testid={`${kind}-show-full`} className="inline-flex items-center gap-1 text-[11px] text-nex-gold hover:underline disabled:opacity-50">
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Eye className="h-3 w-3" />} Show</button>
        ))}
      </div>
      {err && <div data-testid={`${kind}-error`} className="text-[11px] text-red-300 mt-1">{err}</div>}
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent data-testid={`${kind}-confirm-dialog`}>
          <AlertDialogHeader>
            <AlertDialogTitle>Show full {label.toLowerCase()}?</AlertDialogTitle>
            <AlertDialogDescription>The full {label.toLowerCase()} for {resident.first_name} {resident.last_name} will show for 30 seconds. Your name and the time are recorded in the audit log.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid={`${kind}-confirm-cancel`}>Cancel</AlertDialogCancel>
            <AlertDialogAction data-testid={`${kind}-confirm-yes`} onClick={reveal}>Yes, show it</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

const dobShown = (v) => {
  if (!v) return null;
  const m = String(v).match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${m[2]}/${m[3]}/${m[1]}` : String(v).includes("•") ? v : fmtDate(v);
};

/** Date of birth, SSN and who has viewed them. `sa` = the viewer has the "Date of birth, SSN & ID photo" checkbox. */
export function SsnRow({ resident, sa }) {
  const last4 = resident.government_ids?.ssn_last4;
  const dob = resident.dob || resident.date_of_birth;
  const [views, setViews] = useState(null);
  const loadViews = () => sa && reApi.get(`/residents/${resident.id}/ssn/views`).then(setViews).catch(() => {});
  useEffect(() => { loadViews(); }, [resident.id, sa]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const f = (e) => { if (e.detail?.id === resident.id) loadViews(); };
    window.addEventListener("resident:pii-viewed", f); return () => window.removeEventListener("resident:pii-viewed", f);
  }, [resident.id, sa]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <RevealRow resident={resident} can={sa} kind="dob" label="Date of birth" has={!!dob}
        masked={sa ? (dob ? "••/••/••••" : null) : dobShown(dob)} path="dob/reveal" pick={(d) => dobShown(d.dob)} onViewed={loadViews} />
      <div>
        <RevealRow resident={resident} can={sa} kind="ssn" label="SSN" has={!!last4}
          masked={last4 ? `•••-••-${last4}` : null} path="ssn/reveal" pick={(d) => d.ssn} onViewed={loadViews} />
        {sa && views?.total > 0 && (
          <div data-testid="ssn-views" className="mt-1 px-3 text-[10px] text-nex-muted space-y-0.5">
            <div>Full date of birth / SSN / ID viewed {views.total}×{views.total > 3 ? " · latest 3 below, all in the Audit log" : ""}</div>
            {views.views.slice(0, 3).map((v, i) => <div key={i} data-testid={`ssn-view-${i}`}>{WHAT[v.action] || "SSN"} · {v.actor?.name || v.actor?.email} · {fmtDateTime(v.at)}</div>)}
          </div>
        )}
      </div>
    </>
  );
}
