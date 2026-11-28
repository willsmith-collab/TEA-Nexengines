import React, { useState } from "react";
import { CheckCircle2, FileText, RotateCcw, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";
import DispatchInput from "./sch/dispatch/DispatchInput";
import DispatchType from "./sch/dispatch/DispatchType";
import DispatchStaging from "./sch/dispatch/DispatchStaging";

export const openDispatchPdf = async (sid) => {
  try { const b = await schApi.blob(`/dispatch/sessions/${sid}/pdf`); window.open(URL.createObjectURL(b), "_blank", "noopener"); }
  catch (e) { toast.error(schErr(e)); }
};

function Done({ session, result, onAgain, onRetry }) {
  return (
    <div data-testid="dispatch-done" className="max-w-2xl space-y-3">
      <p className="flex items-center gap-2 text-white"><CheckCircle2 className="h-5 w-5 text-emerald-400" /> Dispatched: {result.events.length} calendar event{result.events.length === 1 ? "" : "s"} and {result.cards.length} note card{result.cards.length === 1 ? "" : "s"}.</p>
      {result.failed_events.map((f, i) => <p key={i} data-testid={`dispatch-failed-${i}`} className="flex items-start gap-2 text-sm text-amber-200"><TriangleAlert className="h-4 w-4 shrink-0 mt-0.5" /> "{f.title}" wasn't added: {f.error}</p>)}
      <div className="flex gap-4">
        {result.retry_events?.length > 0 && <button type="button" onClick={onRetry} data-testid="dispatch-retry" className="inline-flex items-center gap-2 text-sm text-amber-200 hover:underline"><RotateCcw className="h-4 w-4" /> Fix and retry {result.retry_events.length} event{result.retry_events.length === 1 ? "" : "s"}</button>}
        <button type="button" onClick={() => openDispatchPdf(session.id)} data-testid="dispatch-open-pdf" className="inline-flex items-center gap-2 text-sm text-nex-gold hover:underline"><FileText className="h-4 w-4" /> Open the audit PDF</button>
        <button type="button" onClick={onAgain} data-testid="dispatch-again" className="inline-flex items-center gap-2 text-sm text-nex-muted hover:text-white"><RotateCcw className="h-4 w-4" /> New dispatch</button>
      </div>
    </div>
  );
}

const STEPS = ["Input", "Document type", "Review", "Dispatched"];

/** Scheduler · Smart Dispatch: PDF or voice → AI document type → staging review → calendar + Communications. */
export default function SmartDispatchContent() {
  const [session, setSession] = useState(null);
  const [draft, setDraft] = useState(null);
  const [result, setResult] = useState(null);
  const step = result ? 3 : draft ? 2 : session ? 1 : 0;
  const reset = () => { setSession(null); setDraft(null); setResult(null); };
  return (
    <div data-testid="smart-dispatch" className="p-5 space-y-5">
      <div className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em]">
        {STEPS.map((s, i) => <span key={s} data-testid={`dispatch-step-${i}`} className={i === step ? "text-nex-gold" : i < step ? "text-nex-silver" : "text-nex-muted/60"}>{i + 1}. {s}{i < 3 ? " ·" : ""}</span>)}
        {step > 0 && step < 3 && <button type="button" onClick={reset} data-testid="dispatch-start-over" className="ml-auto text-nex-muted hover:text-white normal-case tracking-normal">Start over</button>}
      </div>
      {step === 0 && <DispatchInput onStart={setSession} />}
      {step === 1 && <DispatchType session={session} onReady={setDraft} />}
      {step === 2 && <DispatchStaging session={session} draft={draft} onDone={setResult} />}
      {step === 3 && <Done session={session} result={result} onAgain={reset} onRetry={() => { setDraft({ ...draft, events: result.retry_events, notes: [] }); setResult(null); }} />}
    </div>
  );
}
