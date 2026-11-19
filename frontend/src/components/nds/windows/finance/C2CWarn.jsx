import React, { useState } from "react";
import { AlertTriangle, Eye, History } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const inDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const when = (iso) => (iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "never");
const SKIP = { all_green: "all green", no_phone: "no mobile number", not_found: "not found" };

/** Tick box on each NCN board row. */
export const PickBox = ({ r, on, toggle }) => (
  <input type="checkbox" checked={on} onChange={() => toggle(r.id)} onClick={(e) => e.stopPropagation()} data-testid={`c2c-pick-${r.id}`}
    aria-label={`Select ${r.first_name} ${r.last_name}`} className="h-3.5 w-3.5 shrink-0 accent-amber-400 cursor-pointer" />
);

/** "N selected · Send compliance warning": one text per ticked resident with their own red pills and a deadline. */
export function WarnBar({ picked, redIds, setPicked }) {
  const [open, setOpen] = useState(false);
  const [deadline, setDeadline] = useState(inDays(3));
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true);
    try {
      const d = await finApi.post("/penalties/c2c/warn", { resident_ids: picked, deadline });
      const skipped = d.results.filter((x) => SKIP[x.status]);
      toast.success(`Compliance warning sending to ${d.sending} resident${d.sending === 1 ? "" : "s"}${skipped.length ? ` · skipped ${skipped.map((x) => `${x.name || "?"} (${SKIP[x.status]})`).join(", ")}` : ""}`);
      setOpen(false); setPicked([]);
    } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="c2c-warn-bar" className="flex flex-wrap items-center gap-2 px-4 py-2 border-b border-white/5 text-xs">
      <span className="text-nex-muted" data-testid="c2c-warn-count">{picked.length} selected</span>
      <button type="button" onClick={() => setPicked(redIds)} data-testid="c2c-pick-all-red" className="text-nex-muted hover:text-nex-gold underline-offset-2 hover:underline">Select all with red pills ({redIds.length})</button>
      {picked.length > 0 && <button type="button" onClick={() => setPicked([])} data-testid="c2c-pick-clear" className="text-nex-muted hover:text-white">Clear</button>}
      <button type="button" disabled={!picked.length} onClick={() => setOpen(true)} data-testid="c2c-warn-open"
        className="ml-auto inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-amber-400/60 text-amber-200 hover:bg-amber-500/15 disabled:opacity-40 transition-colors">
        <AlertTriangle className="h-3.5 w-3.5" /> Send compliance warning</button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="bg-[#0b1220] border-white/15 text-white" data-testid="c2c-warn-dialog">
          <DialogHeader><DialogTitle>Compliance warning · {picked.length} resident{picked.length === 1 ? "" : "s"}</DialogTitle></DialogHeader>
          <p className="text-sm text-white/70">Each resident gets a short text asking them to open their portal. Their home screen shows their own red pills, what to do to fix each one, what they're doing well, and an "I acknowledge" button. Their SMS pill stays red until they acknowledge, then turns green for 24 hours.</p>
          <label className="block text-xs text-white/60">Fix by
            <input type="date" min={today()} value={deadline} onChange={(e) => setDeadline(e.target.value)} data-testid="c2c-warn-deadline"
              className="mt-1 block w-full bg-black/40 border border-white/15 rounded-sm p-2 text-sm text-white" /></label>
          <p className="text-xs text-amber-200/90 bg-amber-500/10 border border-amber-400/30 rounded-sm p-2" data-testid="c2c-warn-terms">
            The morning after this date, every pill still red becomes an NCN (Non Compliance Notice) with a $10 filing fee per infraction, added to their line of credit. They get a short text and a notice on their portal home screen listing every infraction and the total.</p>
          <div className="flex justify-end"><button type="button" disabled={busy || !deadline} onClick={send} data-testid="c2c-warn-send" className="tick-btn-primary !py-1 !px-3 text-xs">
            {busy ? "Sending…" : `Send ${picked.length} warning${picked.length === 1 ? "" : "s"}`}</button></div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

const STATUS = { error: "text-red-300", pending: "text-amber-200", charged: "text-red-300", cleared: "text-emerald-300", replaced: "text-white/40", enforcing: "text-amber-200" };

/** Last text sent and a short NCN history, inside the resident's SMS dialog. */
export function HistoryPill({ rid }) {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(false);
  const flip = () => { setOpen(!open); if (!open) finApi.get(`/penalties/c2c/${rid}/history`).then(setD).catch((e) => { toast.error(finErr(e)); setD({ warnings: [], ncns: [] }); }); };
  return (
    <div data-testid={`c2c-history-${rid}`} className="contents">
      <button type="button" onClick={flip} data-testid="c2c-history-toggle" aria-expanded={open}
        className="inline-flex items-center gap-1 font-mono text-[9px] tracking-[0.12em] uppercase px-2 py-0.5 rounded-full border border-white/20 text-white/70 hover:text-nex-gold hover:border-nex-gold/50"><History className="h-3 w-3" /> {open ? "Hide" : "View"} history</button>
      {open && (!d ? <p className="basis-full order-last text-xs text-white/40">Loading…</p> : (
        <div className="basis-full order-last space-y-2 text-xs max-h-56 overflow-y-auto" data-testid="c2c-history-panel">
          <p data-testid="c2c-history-last">Last text from this board: <span className="text-white">{when(d.last_text?.at)}</span>{d.last_text ? ` · ${String(d.last_text.status).replace(/_/g, " ")}` : ""}</p>
          <div><p className="text-white/50 mb-1">Compliance warnings</p>{!d.warnings.length ? <p className="text-white/40">None yet</p> : d.warnings.map((w) => (
            <p key={w.id} data-testid={`c2c-history-warn-${w.id}`}>{when(w.sent_at)} · fix by {w.deadline} · {w.red_labels.join(", ")} · <span className={STATUS[w.status] || ""}>{w.status === "charged" ? `charged $${w.total.toFixed(2)} (${w.charged_labels.join(", ")})` : w.status}</span>{w.acknowledged_at ? ` · acknowledged ${when(w.acknowledged_at)}` : w.status === "pending" ? " · not acknowledged" : ""}{w.status === "charged" ? (w.ncn_acknowledged_at ? ` · NCN acknowledged ${when(w.ncn_acknowledged_at)}` : " · NCN not acknowledged") : ""}</p>))}</div>
          <div><p className="text-white/50 mb-1">NCNs ({d.ncn_total || 0})</p>{!d.ncns.length ? <p className="text-white/40">No NCNs</p> : d.ncns.map((n) => (
            <p key={n.id} data-testid={`c2c-history-ncn-${n.id}`}>{when(n.issued_at)} · ${Number(n.amount).toFixed(2)} · {n.status} · <span className="text-white/60">{n.reason}</span></p>))}</div>
        </div>))}
    </div>
  );
}

/** What the compliance warning text would say for this resident right now (nothing is sent). */
export function PreviewPill({ rid }) {
  const [open, setOpen] = useState(false);
  const [deadline, setDeadline] = useState(inDays(3));
  const [d, setD] = useState(null);
  const load = (dl) => { setD(null); finApi.get(`/penalties/c2c/${rid}/warn-preview`, { deadline: dl }).then(setD).catch((e) => { toast.error(finErr(e)); setD({ message: null, red: 0 }); }); };
  const flip = () => { setOpen(!open); if (!open) load(deadline); };
  return (
    <div data-testid={`c2c-preview-${rid}`} className="contents">
      <button type="button" onClick={flip} data-testid="c2c-preview-toggle" aria-expanded={open}
        className="inline-flex items-center gap-1 font-mono text-[9px] tracking-[0.12em] uppercase px-2 py-0.5 rounded-full border border-amber-400/50 text-amber-200 hover:bg-amber-500/15"><Eye className="h-3 w-3" /> {open ? "Hide" : "Preview"} warning text</button>
      {open && (
        <div className="basis-full order-last space-y-2 text-xs" data-testid="c2c-preview-panel">
          <label className="flex items-center gap-2 text-white/60">Fix by
            <input type="date" min={today()} value={deadline} onChange={(e) => { setDeadline(e.target.value); if (e.target.value) load(e.target.value); }} data-testid="c2c-preview-deadline"
              className="bg-black/40 border border-white/15 rounded-sm px-2 py-1 text-white" /></label>
          {!d ? <p className="text-white/40">Loading…</p> : !d.message ? <p className="text-emerald-300" data-testid="c2c-preview-green">All pills are green · no warning would be sent.</p> : (<>
            <p className="text-white/50">Text they get</p>
            <p data-testid="c2c-preview-sms" className="text-[12px] text-white/90 bg-sky-500/10 border border-sky-400/30 rounded-sm p-2">{d.sms}</p>
            <p className="text-white/50">Notice on their portal home screen</p>
            <pre data-testid="c2c-preview-message" className="whitespace-pre-wrap font-sans text-[12px] text-white/90 bg-black/40 border border-white/10 rounded-sm p-2 max-h-56 overflow-y-auto">{d.message}</pre>
            <p className="text-white/40" data-testid="c2c-preview-meta">{d.red} red pill{d.red === 1 ? "" : "s"}{d.has_phone ? "" : " · no mobile number on file, this text can't be sent"}</p>
          </>)}
        </div>)}
    </div>
  );
}
