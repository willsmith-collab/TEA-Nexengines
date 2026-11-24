import React, { useState } from "react";
import { MessageSquareText, Send, X } from "lucide-react";
import { toast } from "sonner";
import { reApi, errMsg } from "@/lib/residentApi";

const SENT = { sent: "texted", queued: "text queued", no_phone: "no phone on file", skipped_no_phone: "no phone on file", skipped_sms_off: "texting off / opted out", invalid_phone: "phone number not valid" };
const inp = "w-full bg-black/40 border border-white/15 rounded-sm px-2 py-1.5 text-sm text-nex-silver focus:border-nex-gold/60 outline-none";

/** Memo + SMS right from a board row: posts to the resident's Memo Board and texts them. */
export default function MemoSmsPill({ resident }) {
  const [open, setOpen] = useState(false);
  const [sms, setSms] = useState(null);
  const [f, setF] = useState({ subject: "", body: "", send_text: true });
  const [busy, setBusy] = useState(false);
  const rid = resident.id;
  const show = () => {
    setOpen(!open);
    if (!sms) reApi.get("/memos/compose-info", { resident_id: rid }).then((d) => setSms(d.sms || { available: true })).catch(() => setSms({ available: true }));
  };
  const noText = sms && !sms.available;
  const post = async () => {
    setBusy(true);
    try {
      const m = await reApi.post("/memos", { ...f, send_text: f.send_text && !noText, resident_id: rid });
      toast.success(`Memo posted to ${resident.first_name}${f.send_text && !noText ? ` · ${SENT[m.sms?.status] || m.sms?.status || "text sent"}` : ""}`);
      setF({ subject: "", body: "", send_text: true }); setOpen(false);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="relative">
      <button type="button" onClick={show} data-testid={`memo-sms-pill-${rid}`} title={`Memo + text ${resident.first_name}`}
        className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.18em] uppercase px-2 py-1.5 border border-violet-400/50 text-violet-200 hover:bg-violet-500/10">
        <MessageSquareText className="h-3.5 w-3.5" /><span className="hidden sm:inline">Memo · SMS</span>
      </button>
      {open && (
        <div data-testid={`memo-sms-pop-${rid}`} className="absolute right-0 z-30 mt-1 w-80 max-w-[90vw] p-3 border border-white/15 bg-[#0b0d12] shadow-xl space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-violet-200">Memo · {resident.first_name} {resident.last_name}</span>
            <button type="button" onClick={() => setOpen(false)} data-testid={`memo-sms-close-${rid}`} aria-label="Close" className="text-nex-muted hover:text-nex-silver"><X className="h-3.5 w-3.5" /></button>
          </div>
          <input value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} placeholder="Subject" data-testid={`memo-sms-subject-${rid}`} className={inp} />
          <textarea rows={3} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} placeholder="Message to the resident…" data-testid={`memo-sms-body-${rid}`} className={inp} />
          <label className={`text-[11px] inline-flex items-center gap-1.5 ${noText ? "text-nex-muted/60" : "text-nex-muted"}`}>
            <input type="checkbox" checked={f.send_text && !noText} disabled={noText} onChange={(e) => setF({ ...f, send_text: e.target.checked })} data-testid={`memo-sms-text-${rid}`} /> Also text the resident
          </label>
          {noText && <p className="text-[11px] text-amber-300" data-testid={`memo-sms-reason-${rid}`}>{sms.reason}</p>}
          <button type="button" onClick={post} disabled={busy || !f.subject.trim() || !f.body.trim()} data-testid={`memo-sms-send-${rid}`}
            className="w-full inline-flex justify-center items-center gap-1.5 px-3 py-1.5 border border-nex-gold/60 text-nex-gold font-mono text-[10px] uppercase tracking-[0.18em] hover:bg-nex-gold/10 disabled:opacity-40">
            <Send className="h-3 w-3" /> {busy ? "Sending…" : "Post memo"}
          </button>
        </div>
      )}
    </div>
  );
}
