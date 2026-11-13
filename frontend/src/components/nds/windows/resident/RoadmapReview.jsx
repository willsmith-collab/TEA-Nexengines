import React, { useState } from "react";
import { Check, CornerUpLeft } from "lucide-react";
import { toast } from "sonner";
import { reApi, errMsg } from "@/lib/residentApi";

/** Staff: approve one Life Pass roadmap answer, or send it back to the resident's Life Pass with a note. */
export function RoadmapReviewActions({ rid, stage, index, onDone }) {
  const [more, setMore] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const tid = `roadmap-review-${rid}-${stage}-${index}`;
  const go = async (decision) => {
    setBusy(true);
    try {
      await reApi.post(`/residents/${rid}/roadmap/${stage}/questions/${index}/review`, { decision, note });
      toast.success(decision === "approve" ? "Answer approved" : "Sent back · it's on their PACT Life Pass again with your note");
      onDone?.();
      window.dispatchEvent(new Event("re:roadmap-reviewed"));
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };
  return (
    <div className="flex flex-wrap items-center gap-2 mt-1.5" data-testid={tid}>
      {!more ? <>
        <button type="button" disabled={busy} onClick={() => go("approve")} data-testid={`${tid}-approve`} className="inline-flex items-center gap-1 text-[11px] border border-emerald-400/50 text-emerald-200 px-2 py-0.5 hover:bg-emerald-400/10 disabled:opacity-50"><Check className="h-3 w-3" />Approve</button>
        <button type="button" disabled={busy} onClick={() => setMore(true)} data-testid={`${tid}-more`} className="inline-flex items-center gap-1 text-[11px] border border-amber-400/50 text-amber-200 px-2 py-0.5 hover:bg-amber-400/10 disabled:opacity-50"><CornerUpLeft className="h-3 w-3" />Ask for more</button>
      </> : <>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What should they add? (they'll see this)" data-testid={`${tid}-note`} className="flex-1 min-w-[180px] bg-black/40 border border-white/15 px-2 py-1 text-xs text-nex-silver" />
        <button type="button" disabled={busy || note.trim().length < 5} onClick={() => go("more")} data-testid={`${tid}-send`} className="text-[11px] border border-amber-400/50 text-amber-200 px-2 py-0.5 hover:bg-amber-400/10 disabled:opacity-50">{busy ? "Sending…" : "Send back"}</button>
        <button type="button" onClick={() => setMore(false)} data-testid={`${tid}-cancel`} className="text-[11px] text-nex-muted hover:text-white">Cancel</button>
      </>}
    </div>
  );
}

/** Pillar Board: every Life Pass roadmap answer waiting for staff, grouped under the 'Needs review' queue. */
export function RoadmapReviewList({ rows, onDone }) {
  const items = rows.flatMap((r) => (r.roadmap_review || []).map((x) => ({ ...x, rid: r.resident_id, name: r.name })));
  if (!items.length) return null;
  return (
    <div data-testid="pillar-board-roadmap-review" className="border border-red-400/30 bg-red-500/[0.04] rounded-sm p-3 space-y-3">
      <div className="font-mono text-[10px] tracking-[0.18em] uppercase text-red-200">Life Pass roadmap answers · needs review · {items.length}</div>
      {items.map((x) => (
        <div key={`${x.rid}-${x.stage}-${x.index}`} data-testid={`pillar-board-roadmap-item-${x.rid}-${x.stage}-${x.index}`} className="text-xs border-t border-white/5 pt-2">
          <div className="text-nex-silver"><b>{x.name}</b> · {x.title} · {x.label} <span className="text-nex-muted">· sent {x.answered_at ? new Date(x.answered_at).toLocaleDateString() : "—"}</span></div>
          <div className="text-nex-muted">{x.prompt}</div>
          <div className="text-nex-silver mt-1 whitespace-pre-wrap">{x.answer}</div>
          {x.ai?.verdict === "needs_more" && x.ai.feedback && <div className="text-[11px] text-nex-muted mt-0.5">AI note for staff: {x.ai.feedback}</div>}
          <RoadmapReviewActions rid={x.rid} stage={x.stage} index={x.index} onDone={onDone} />
        </div>
      ))}
    </div>
  );
}
