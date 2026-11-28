import React, { useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";

export const DOC_TYPES = { case_note: "Case note", business_meeting: "Business meeting", agenda: "Agenda", basic_notes: "Basic notes" };

/** Step 2: the AI's best guess at the document type; confirm or change it. */
export default function DispatchType({ session, onReady }) {
  const [type, setType] = useState(session.guess.doc_type);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { onReady(await schApi.post(`/dispatch/sessions/${session.id}/confirm`, { doc_type: type })); }
    catch (e) { toast.error(schErr(e)); } finally { setBusy(false); }
  };
  return (
    <div data-testid="dispatch-type" className="max-w-xl border border-nex-gold/30 bg-nex-gold/[0.04] rounded-sm p-5 space-y-4">
      <div className="flex items-start gap-3">
        <Sparkles className="h-5 w-5 text-nex-gold shrink-0 mt-0.5" />
        <div>
          <p className="text-white">This looks like a <b data-testid="dispatch-type-guess">{DOC_TYPES[session.guess.doc_type]}</b>
            <span className="text-nex-muted text-xs ml-2">{session.guess.confidence}% sure</span></p>
          <p className="text-sm text-nex-muted mt-1">{session.guess.reason}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <select value={type} onChange={(e) => setType(e.target.value)} data-testid="dispatch-type-select"
          className="bg-black/40 border border-white/15 rounded-sm px-2 py-2 text-sm text-nex-silver focus:outline-none focus:border-nex-gold/60">
          {Object.entries(DOC_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <button type="button" onClick={go} disabled={busy} data-testid="dispatch-type-confirm"
          className="px-4 py-2 bg-nex-gold text-black text-sm font-semibold rounded-sm disabled:opacity-40 inline-flex items-center gap-2">
          {busy && <Loader2 className="h-4 w-4 animate-spin" />} {busy ? "Cleaning up and pulling out events and notes…" : `Confirm: ${DOC_TYPES[type]}`}
        </button>
      </div>
    </div>
  );
}
