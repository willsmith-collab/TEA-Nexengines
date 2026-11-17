import React, { useState } from "react";
import { MessageSquare } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr } from "@/lib/financeApi";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const AREAS = [["employed", "Employed"], ["schedule", "Schedule"], ["paycheck", "Paycheck"], ["rent_pact", "Rent & PACT"], ["checkin", "Check-in"],
  ["session", "CM session"], ["documents", "Docs"], ["baseline", "Baseline"], ["ncn", "No NCN"]];
const TIP = { employed: "Marked employed with an employer", schedule: "Work shifts on the schedule this week", paycheck: "Paycheck or invoice logged this week",
  rent_pact: "Rent and PACT Fee not behind", checkin: "Weekly check-in in the last 7 days", session: "Case manager session in the last 7 days",
  documents: "Every required document signed", baseline: "C2C baseline completed", ncn: "No open NCN" };

/** Every C2C compliance area for one resident: green met, red not. */
export function C2CPills({ r, a, open }) {
  const v = { employed: r.employed && !!r.employer, schedule: !!r.work_hours, paycheck: r.paycheck_this_week || (r.week_invoices || []).length > 0, ncn: !open, ...(a || {}) };
  return (
    <div className="flex flex-wrap gap-1" data-testid={`c2c-pills-${r.id}`}>
      {AREAS.map(([k, label]) => (
        <span key={k} title={`${TIP[k]} · ${v[k] ? "in compliance" : "not in compliance"}`} data-testid={`c2c-${k}-${r.id}`} data-ok={v[k] ? "yes" : "no"}
          className={`font-mono text-[9px] tracking-[0.12em] uppercase px-1.5 py-0.5 rounded-full border whitespace-nowrap ${v[k] ? "border-emerald-400/60 text-emerald-300 bg-emerald-500/10" : "border-red-400/60 text-red-300 bg-red-500/10"}`}>{label}</span>))}
    </div>
  );
}

/** Text the resident straight from the board. */
export function TextPill({ r }) {
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true);
    try { const d = await finApi.post(`/penalties/c2c/${r.id}/text`, { message: msg }); toast.success(d.status === "sent" ? `Text sent to ${r.first_name}` : `Text ${d.status}`); setOpen(false); setMsg(""); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return <>
    <button type="button" onClick={() => setOpen(true)} data-testid={`c2c-sms-${r.id}`} title="Send a text to this resident"
      className="inline-flex items-center gap-1 font-mono text-[9px] tracking-[0.12em] uppercase px-1.5 py-0.5 rounded-full border border-sky-400/60 text-sky-200 hover:bg-sky-500/15"><MessageSquare className="h-3 w-3" /> SMS</button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="bg-[#0b1220] border-white/15 text-white" data-testid={`c2c-sms-dialog-${r.id}`}>
        <DialogHeader><DialogTitle>Text {r.first_name} {r.last_name}</DialogTitle></DialogHeader>
        <textarea value={msg} onChange={(e) => setMsg(e.target.value)} rows={4} maxLength={600} placeholder="Type your message" data-testid="c2c-sms-message"
          className="w-full bg-black/40 border border-white/15 rounded-sm p-2 text-sm" />
        <div className="flex justify-between items-center text-xs text-white/50"><span>{msg.length}/600</span>
          <button type="button" disabled={busy || !msg.trim()} onClick={send} data-testid="c2c-sms-send" className="tick-btn-primary !py-1 !px-3 text-xs">{busy ? "Sending…" : "Send text"}</button></div>
      </DialogContent>
    </Dialog>
  </>;
}
