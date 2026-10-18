import React, { useCallback, useEffect, useState } from "react";
import { Loader2, ShieldAlert, ShieldCheck, Sparkles, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { pillarApi, pillarErr } from "@/lib/pillarApi";

const REL = { on_topic: ["On topic", "text-emerald-300 border-emerald-400/40"], partly_on_topic: ["Partly on topic", "text-amber-200 border-amber-400/40"],
  low_relevance: ["Low relevance", "text-red-300 border-red-400/40"] };
let tonesCache = null;

/** AI grade (relevance + authenticity) and the style picker that redrafts the editable reply. */
export function AIReview({ assignment, onDraft }) {
  const [rev, setRev] = useState(assignment.ai_review || null);
  const [tones, setTones] = useState(tonesCache?.tones || []);
  const [tone, setTone] = useState(assignment.ai_review?.tone || tonesCache?.default_by_pillar?.[assignment.pillar_id] || "mentor");
  const [busy, setBusy] = useState(false);
  const id = assignment.id;
  const load = useCallback(() => pillarApi.get(`/pillar-assignments/${id}/ai-review`).then((d) => { setRev(d.ai_review); return d.ai_review; })
    .catch(() => { setRev((r) => ({ ...(r || {}), status: "pending", retry: Date.now() })); return null; }), [id]);
  useEffect(() => {
    if (!tonesCache) pillarApi.get("/ai-review/tones").then((d) => { tonesCache = d; setTones(d.tones); if (!assignment.ai_review?.tone) setTone(d.default_by_pillar[assignment.pillar_id] || "mentor"); }).catch(() => {});
    load().then((r) => { if (r?.draft?.text) onDraft(r.draft.text, false); });
  }, [load]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (rev?.status !== "pending") return undefined;
    const t = setTimeout(() => load().then((r) => { if (r?.status === "ready") onDraft(r.draft.text, false); }), 5000);
    return () => clearTimeout(t);
  }, [rev, load, onDraft]);
  const redraft = async () => {
    setBusy(true);
    try {
      const d = await pillarApi.post(`/pillar-assignments/${id}/ai-review`, { tone }); setRev(d.ai_review);
      if (d.ai_review.status === "ready") { onDraft(d.ai_review.draft.text, true); toast.success(`New draft · ${d.ai_review.draft.tone_label}`); } else toast.error(d.ai_review.error || "The AI couldn't finish. Try again.");
    }
    catch (e) { toast.error(pillarErr(e)); } finally { setBusy(false); }
  };
  const [rl, rcls] = REL[rev?.relevance?.verdict] || [];
  const ok = rev?.integrity?.verdict === "authentic";
  return (
    <div data-testid={`ai-review-${id}`} className="p-3 rounded-sm border border-sky-400/25 bg-sky-500/[0.04] space-y-2">
      <div className="flex items-center gap-1.5 font-mono text-[9px] tracking-[0.18em] uppercase text-sky-300"><Sparkles className="h-3 w-3" /> AI review</div>
      {(!rev || rev.status === "pending") && <p data-testid={`ai-review-pending-${id}`} className="text-sm text-nex-muted flex items-center gap-2"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Reviewing their answer and drafting a reply…</p>}
      {rev?.status === "failed" && <p data-testid={`ai-review-failed-${id}`} className="text-sm text-red-300">{rev.error}</p>}
      {rev?.status === "ready" && <>
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid={`ai-relevance-${id}`} className={`px-2 py-0.5 rounded-full border text-[11px] ${rcls}`}>{rl} · {rev.relevance?.score ?? "—"}/100</span>
          <span data-testid={`ai-integrity-${id}`} className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11px] ${ok ? "text-emerald-300 border-emerald-400/40" : "text-amber-200 border-amber-400/40"}`}>
            {ok ? <ShieldCheck className="h-3 w-3" /> : <ShieldAlert className="h-3 w-3" />}{ok ? "Looks genuine" : "Check with resident"}</span>
        </div>
        <p className="text-sm text-nex-silver" data-testid={`ai-summary-${id}`}>{rev.summary}</p>
        <p className="text-xs text-nex-muted">{rev.relevance?.reason} {rev.integrity?.reason}</p>
        {!ok && rev.integrity?.verify_questions?.length > 0 && <ul data-testid={`ai-verify-questions-${id}`} className="text-xs text-amber-100/90 list-disc pl-5 space-y-0.5">
          {rev.integrity.verify_questions.map((q) => <li key={q}>{q}</li>)}</ul>}
      </>}
      <div className="flex flex-wrap items-center gap-1.5 pt-1" role="radiogroup" aria-label="Reply style">
        {tones.map((t) => <button key={t.key} type="button" role="radio" aria-checked={tone === t.key} title={t.description} onClick={() => setTone(t.key)} data-testid={`ai-tone-${t.key}-${id}`}
          className={`px-2.5 py-1 rounded-full border text-[11px] transition-colors ${tone === t.key ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`}>{t.label}</button>)}
        <button type="button" disabled={busy || rev?.status === "pending"} onClick={redraft} data-testid={`ai-redraft-${id}`}
          className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 border border-sky-400/50 text-sky-300 rounded-sm font-mono text-[9px] tracking-[0.16em] uppercase hover:bg-sky-500/10 disabled:opacity-40">
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wand2 className="h-3 w-3" />} Redraft in this style</button>
      </div>
    </div>
  );
}
