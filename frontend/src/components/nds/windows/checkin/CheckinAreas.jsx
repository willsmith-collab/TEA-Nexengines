import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { CheckCircle2, AlertTriangle } from "lucide-react";
import { reApi, errMsg } from "@/lib/residentApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const MIN = 5;

/** Every profile area a weekly check-in must touch: complete, or a staff note on why not. Submit stays locked until all are covered. */
export default function CheckinAreas({ rec, reload }) {
  const [d, setD] = useState(null);
  const [notes, setNotes] = useState({});
  const [busy, setBusy] = useState(false);
  const load = () => reApi.get(`/checkins/${rec.id}/areas`).then((x) => { setD(x); setNotes(Object.fromEntries(x.areas.map((a) => [a.key, a.note || ""]))); }).catch((e) => toast.error(errMsg(e)));
  useEffect(() => { load(); }, [rec.id, rec.status]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  const save = async () => {
    setBusy(true);
    try { const x = await reApi.patch(`/checkins/${rec.id}/area-notes`, { notes }); setD(x); toast.success(x.ready ? "All areas covered · ready to submit" : "Notes saved"); reload?.(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const covered = d.areas.filter((a) => a.ok || (notes[a.key] || "").trim().length >= MIN).length;
  const dirty = d.areas.some((a) => (notes[a.key] || "") !== (a.note || ""));
  return (
    <div data-testid="re-ck-areas" className="p-4 border border-nex-gold/30 rounded-sm space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-serif text-nex-silver">Profile areas</span>
        <span className={`font-mono text-[10px] uppercase tracking-[0.16em] ${covered === d.areas.length ? "text-emerald-300" : "text-yellow-300"}`} data-testid="re-ck-areas-count">
          {covered}/{d.areas.length} covered{d.locked ? " · recorded at submit" : ""}</span>
      </div>
      {!d.locked && <p className="text-[11px] text-nex-muted">Every area must be complete, or have a note saying why it isn't. Submit unlocks once all {d.areas.length} are covered.</p>}
      <ul className="divide-y divide-white/5">
        {d.areas.map((a) => (
          <li key={a.key} className="py-2 space-y-1" data-testid={`re-ck-area-${a.key}`}>
            <div className="flex items-start gap-2">
              {a.ok ? <CheckCircle2 className="h-4 w-4 text-emerald-300 shrink-0 mt-0.5" /> : <AlertTriangle className="h-4 w-4 text-yellow-300 shrink-0 mt-0.5" />}
              <div className="min-w-0"><div className="text-sm text-nex-silver">{a.label}</div><div className="text-xs text-nex-muted break-words">{a.text}</div></div>
            </div>
            {!a.ok && (d.locked ? <div className="text-xs text-nex-silver pl-6">Note: {a.note || "—"}</div>
              : <input value={notes[a.key] || ""} onChange={(e) => setNotes((x) => ({ ...x, [a.key]: e.target.value }))} placeholder="Why isn't this complete? (required)"
                data-testid={`re-ck-area-note-${a.key}`} className={`${field} block w-[calc(100%-1.5rem)] ml-6 box-border`} />)}
          </li>
        ))}
      </ul>
      {!d.locked && <div className="flex justify-end gap-2">
        <button type="button" onClick={load} data-testid="re-ck-areas-refresh" className="font-mono text-[10px] uppercase tracking-[0.16em] text-nex-muted hover:text-nex-silver">Re-check areas</button>
        <button type="button" disabled={busy || !dirty} onClick={save} data-testid="re-ck-areas-save" className={btnGold}>{busy ? "Saving…" : "Save notes"}</button>
      </div>}
    </div>
  );
}
