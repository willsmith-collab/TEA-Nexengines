import React, { useEffect, useState } from "react";
import axios from "axios";
import { ArrowLeftRight, Check, CheckCircle2, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { useFloatingWindows } from "@/lib/floatingWindows";
import { BUCKET_LABEL, finApi, finErr, money } from "@/lib/financeApi";
import { PaycheckRow } from "@/components/nds/windows/finance/PaychecksTab";
import { AskAI } from "@/components/nds/AskAI";

const API = process.env.REACT_APP_BACKEND_URL;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem("nex_token")}` } });
const STEPS = ["Compare", "Remove the duplicate", "Keep the real one", "Check the balance"];
const FIELDS = [["Pay dates", (p) => `${p.pay_period_start} → ${p.pay_period_end}`], ["Gross", (p) => money(p.gross_amount)], ["Employer", (p) => p.employer || "—"],
  ["Split", (p) => Object.entries(p.split || {}).filter(([, v]) => v).map(([k, v]) => `${BUCKET_LABEL[k] || k} ${money(v)}`).join(" · ") || "—"],
  ["Source", (p) => (p.source_info?.kind === "invoice" ? `Invoice-backed #${p.source_info.invoice_short_id || ""}` : "Hand-entered")],
  ["Status", (p) => p.status.replace(/_/g, " ")], ["In the ledger", (p) => (p.posted ? "Yes, money posted" : "No")]];

function Card({ p, other, role }) {
  const remove = role === "remove";
  return (
    <div data-testid={`dup-card-${role}`} className={`flex-1 min-w-[240px] p-4 rounded-sm border ${remove ? "border-red-400/50 bg-red-500/[0.06]" : "border-emerald-400/50 bg-emerald-500/[0.06]"}`}>
      <div className={`font-mono text-[10px] tracking-[0.2em] uppercase mb-2 ${remove ? "text-red-300" : "text-emerald-300"}`}>{remove ? "Remove · duplicate" : "Keep · real paycheck"}</div>
      <dl className="space-y-1.5 text-sm">
        {FIELDS.map(([label, f]) => {
          const diff = other && f(p) !== f(other);
          return <div key={label} className="flex gap-2"><dt className="w-24 shrink-0 text-nex-muted text-xs pt-0.5">{label}</dt>
            <dd data-testid={`dup-${role}-${label.replace(/\W+/g, "-").toLowerCase()}`} className={diff ? "text-amber-200 font-medium" : "text-nex-silver"}>{f(p)}{diff && <span className="ml-1 text-[9px] font-mono uppercase text-amber-300">differs</span>}</dd></div>;
        })}
      </dl>
    </div>
  );
}

/** "Fix it with me" for a duplicate paycheck: finds the match, recommends which to remove, and does each step after you confirm. */
export default function FixDuplicateContent({ win }) {
  const { closeWindow } = useFloatingWindows();
  const [d, setD] = useState(null);
  const [step, setStep] = useState(0);
  const [chat, setChat] = useState([]);
  const [swap, setSwap] = useState(false);
  const [busy, setBusy] = useState(false);
  const [before, setBefore] = useState(null);
  const [after, setAfter] = useState(null);
  const [note, setNote] = useState("");
  const [cleared, setCleared] = useState(null);
  const [keepError, setKeepError] = useState(null);
  const [restored, setRestored] = useState(false);
  const [sure, setSure] = useState(false);
  const pid = win.payload.paycheckId;
  useEffect(() => {
    axios.get(`${API}/api/problems/duplicate/${pid}`, auth()).then((r) => {
      setD(r.data);
      return finApi.get(`/residents/${r.data.paycheck.resident_id}/balances`).then(setBefore);
    }).catch((e) => setD({ error: e?.response?.data?.detail || "Couldn't load this paycheck" }));
  }, [pid]);
  if (!d) return <div className="p-6 flex items-center gap-2 text-sm text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Searching for the matching paycheck…</div>;
  if (d.error) return <p className="p-6 text-sm text-red-300" data-testid="dup-error">{d.error}</p>;
  const rec = d.recommendation;
  const am = d.archived_match;
  if (!rec && am && !restored) {
    const by = am.archived_by?.name || "someone";
    const restore = async () => {
      setBusy(true);
      try {
        await axios.post(`${API}/api/archive/items/paychecks/unarchive`, { ids: [am.id] }, auth());
        toast.success("Restored · its money is back in the balances");
        setRestored(true);
        const r = await axios.get(`${API}/api/problems/duplicate/${pid}`, auth());
        setD(r.data);
        setBefore(await finApi.get(`/residents/${r.data.paycheck.resident_id}/balances`));
        window.dispatchEvent(new CustomEvent("fin:paycheck-logged"));
      } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
    };
    return (
      <div className="p-5 space-y-4" data-testid="dup-archived-match">
        <p className="text-sm text-amber-200">Found it. The paycheck this one duplicates was <b>archived</b> on {String(am.archived_at).slice(0, 10)} by {by}{am.archive_reason ? ` ("${am.archive_reason}")` : ""}.</p>
        <p className="text-sm text-nex-silver">That means both copies are out of the balances right now. One of them has to stay. Usually the approved, typed-in paycheck is the real one.</p>
        <div className="flex flex-wrap gap-3"><Card p={am} other={d.paycheck} role="keep" /><Card p={d.paycheck} other={am} role="remove" /></div>
        <ol className="list-decimal pl-5 text-sm text-nex-silver space-y-1">
          <li>Restore the archived paycheck. Its money goes back into the balances.</li>
          <li>Then I'll walk you through removing this flagged copy.</li>
        </ol>
        <button type="button" disabled={busy} onClick={restore} data-testid="dup-restore" className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-emerald-400/60 text-emerald-300 font-mono text-[10px] tracking-[0.18em] uppercase rounded-sm hover:bg-emerald-500/10 disabled:opacity-40">
          {busy && <Loader2 className="h-3 w-3 animate-spin" />} Restore it and continue</button>
      </div>
    );
  }
  if (!rec) return <div className="p-6 text-sm text-nex-silver space-y-2" data-testid="dup-no-match"><p>No other paycheck covers the same work week, so this one may not be a duplicate.</p><p className="text-nex-muted">Open it in Campus Residents → Financial, check the pay stub, then press Keep (or Approve) to clear the flag.</p></div>;
  const all = [d.paycheck, ...d.matches];
  const byId = (id) => all.find((p) => p.id === id);
  let rm = byId(rec.remove_id), kp = byId(rec.keep_id);
  if (swap) [rm, kp] = [kp, rm];
  const method = rm.posted ? "archive" : "void";
  const kpNeedsApproval = ["flagged", "pending_verification"].includes(kp.status);
  const defaultNote = `Duplicate of the ${kp.pay_period_start} → ${kp.pay_period_end} paycheck (${money(kp.gross_amount)}). Removed with Fix it with me.`;
  const run = async (fn, msg, next) => {
    setBusy(true);
    try { await fn(); toast.success(msg); setStep(next); window.dispatchEvent(new CustomEvent("fin:paycheck-logged")); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  const remove = () => run(() => (method === "void"
    ? finApi.patch(`/paychecks/${rm.id}/void`, { notes: note || defaultNote })
    : axios.post(`${API}/api/archive/items/paychecks/archive`, { ids: [rm.id], notes: note || defaultNote }, auth())), method === "void" ? "Duplicate voided" : "Duplicate archived · its money left the balances", 2);
  const keep = async () => {
    setBusy(true);
    try { await finApi.patch(`/paychecks/${kp.id}/verify`); toast.success("Real paycheck approved"); setKeepError(null); setStep(3); window.dispatchEvent(new CustomEvent("fin:paycheck-logged")); }
    catch (e) { setKeepError(finErr(e)); } finally { setBusy(false); }
  };
  const check = () => Promise.all([finApi.get(`/residents/${kp.resident_id}/balances`), axios.get(`${API}/api/problems`, auth())])
    .then(([b, p]) => { setAfter(b); setCleared(!p.data.problems.some((x) => x.id.endsWith(`:${rm.id}`))); });
  const btn = "inline-flex items-center gap-1.5 px-3 py-1.5 border rounded-sm font-mono text-[10px] tracking-[0.18em] uppercase disabled:opacity-40";
  return (
    <div data-testid="fix-duplicate" className="p-5 space-y-5">
      <ol className="flex flex-wrap gap-2" data-testid="dup-steps">
        {STEPS.map((s, i) => <li key={s} data-testid={`dup-step-${i}`} className={`px-2.5 py-1 rounded-full border font-mono text-[9px] tracking-[0.16em] uppercase ${i === step ? "border-nex-gold text-nex-gold bg-nex-gold/10" : i < step ? "border-emerald-400/40 text-emerald-300" : "border-white/10 text-nex-muted"}`}>{i < step ? "✓ " : `${i + 1}. `}{s}</li>)}
      </ol>
      {step === 0 && <>
        <div className="space-y-1" data-testid="dup-why">{rec.why.map((w) => <p key={w} className="text-sm text-nex-silver">• {w}</p>)}</div>
        <div className="flex flex-wrap gap-3"><Card p={rm} other={kp} role="remove" /><Card p={kp} other={rm} role="keep" /></div>
        <div className="flex flex-wrap gap-2">
          {rm.posted && !kp.posted && kp.source_info?.kind !== "invoice" && !sure && (
            <div data-testid="dup-swap-warning" className="w-full p-3 border border-red-400/40 bg-red-500/[0.06] rounded-sm text-sm text-red-200">
              Careful: the one marked Remove is approved and its money is in the ledger, and the one you'd keep never posted. This is usually backwards.
              <button type="button" onClick={() => setSure(true)} data-testid="dup-swap-sure" className="ml-2 underline">I'm sure</button>
            </div>
          )}
          <button type="button" disabled={rm.posted && !kp.posted && kp.source_info?.kind !== "invoice" && !sure} onClick={() => setStep(1)} data-testid="dup-confirm-choice" className={`${btn} border-nex-gold text-nex-gold hover:bg-nex-gold/10`}><Check className="h-3 w-3" /> Yes, that's right</button>
          <button type="button" onClick={() => { setSwap((s) => !s); setSure(false); }} data-testid="dup-swap" className={`${btn} border-white/15 text-nex-muted hover:text-nex-silver`}><ArrowLeftRight className="h-3 w-3" /> No, swap them</button>
        </div>
      </>}
      {step === 1 && <div className="space-y-3">
        <p className="text-sm text-nex-silver">I'll {method === "void" ? "void" : "archive"} the <b>{rm.pay_period_start} → {rm.pay_period_end}</b> paycheck ({money(rm.gross_amount)}).
          {method === "void" ? " It never posted to the ledger, so no balance changes." : " Its money is in the ledger, so archiving it also takes that money out of the balances (you can unarchive it later)."}</p>
        <label className="block text-xs text-nex-muted">Note (saved on the paycheck)
          <textarea rows={2} value={note || defaultNote} onChange={(e) => setNote(e.target.value)} data-testid="dup-note" className="mt-1 w-full bg-black/40 border border-white/10 rounded-sm p-2 text-sm text-nex-silver" /></label>
        <button type="button" disabled={busy} onClick={remove} data-testid="dup-do-remove" className={`${btn} border-red-400/60 text-red-300 hover:bg-red-500/10`}>{busy && <Loader2 className="h-3 w-3 animate-spin" />} {method === "void" ? "Void the duplicate" : "Archive the duplicate"}</button>
      </div>}
      {step === 2 && <div className="space-y-3">
        {kpNeedsApproval ? <>
          <p className="text-sm text-nex-silver">Now approve the real paycheck (<b>{kp.pay_period_start} → {kp.pay_period_end}</b>, {money(kp.gross_amount)}) so it counts in the balances.</p>
          {keepError && <div data-testid="dup-keep-error" className="p-3 border border-amber-400/40 bg-amber-500/[0.06] rounded-sm text-sm space-y-2">
            <p className="text-amber-200">It can't be approved yet: {keepError}</p>
            <p className="text-nex-silver">Fix it right here: press Edit, correct the split so it adds up to the gross, Save, then press Approve again.</p>
            <ul className="border border-white/10 rounded-sm"><PaycheckRow pc={kp} inCampus onChanged={async () => {
              setKeepError(null);
              const r = await axios.get(`${API}/api/problems/duplicate/${pid}`, auth()).catch(() => null);
              const fresh = r && [r.data.paycheck, ...r.data.matches].find((p) => p.id === kp.id);
              if (fresh && fresh.status === "verified") setStep(3); else if (r) setD(r.data);
            }} /></ul>
          </div>}
          <button type="button" disabled={busy} onClick={keep} data-testid="dup-do-keep" className={`${btn} border-emerald-400/60 text-emerald-300 hover:bg-emerald-500/10`}>{busy && <Loader2 className="h-3 w-3 animate-spin" />} Approve the real paycheck</button>
        </> : <>
          <p className="text-sm text-nex-silver" data-testid="dup-keep-ok">The real paycheck is already approved. Nothing to do here.</p>
          <button type="button" onClick={() => setStep(3)} data-testid="dup-keep-next" className={`${btn} border-nex-gold text-nex-gold hover:bg-nex-gold/10`}>Next</button>
        </>}
      </div>}
      {step === 3 && <div className="space-y-3">
        {!after ? <button type="button" onClick={check} data-testid="dup-do-check" className={`${btn} border-nex-gold text-nex-gold hover:bg-nex-gold/10`}>Check the balance</button> : <>
          <table className="text-sm" data-testid="dup-balance-table"><thead><tr className="text-nex-muted text-xs"><th className="text-left pr-6">Bucket</th><th className="text-right pr-6">Before</th><th className="text-right">Now</th></tr></thead>
            <tbody>{Object.keys(after.balances || after).filter((k) => typeof (after.balances || after)[k] === "number" && (["checking", "savings", "loan", "escrow"].includes(k) || (after.balances || after)[k] !== (before?.balances || before || {})[k])).map((k) => {
              const a = (after.balances || after)[k], b = (before?.balances || before || {})[k];
              return <tr key={k}><td className="pr-6 text-nex-silver">{BUCKET_LABEL[k] || k}</td><td className="pr-6 text-right font-mono text-nex-muted">{money(b ?? 0)}</td><td className={`text-right font-mono ${a !== b ? "text-amber-200" : "text-nex-silver"}`}>{money(a)}</td></tr>;
            })}</tbody></table>
          {cleared ? <p className="flex items-center gap-2 text-sm text-emerald-300" data-testid="dup-done"><CheckCircle2 className="h-4 w-4" /> Fixed. The duplicate is gone and the problem has cleared from the Problems Inbox.</p>
            : <p className="text-sm text-amber-200" data-testid="dup-not-cleared">The duplicate is handled, but the Problems Inbox still lists it. Refresh the inbox in a minute; if it stays, open the paycheck in Campus Residents → Financial.</p>}
          <button type="button" onClick={() => closeWindow(win.id)} data-testid="dup-close" className={`${btn} border-white/15 text-nex-muted hover:text-nex-silver`}>Done</button>
        </>}
      </div>}
      <AskAI code="paycheck_duplicate" title="Paycheck looks like a duplicate" details={`${d.paycheck.employer || ""} · ${d.paycheck.pay_period_start} → ${d.paycheck.pay_period_end} · ${money(d.paycheck.gross_amount)} · ${(rec.why || []).join(" ")}`}
        step={STEPS[step]} history={chat} setHistory={setChat} testid="dup-ask" />
    </div>
  );
}
