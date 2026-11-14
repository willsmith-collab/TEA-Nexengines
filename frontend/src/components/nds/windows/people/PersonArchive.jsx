import React, { useState } from "react";
import { toast } from "sonner";
import { peopleApi, peopleErr } from "@/lib/peopleApi";
import { GoldButton, inputCls, labelCls } from "@/components/nds/windows/resident/ui";

/** Archive (turns off their sign-in and cancels what's waiting) or restore, with a history of who did it. */
export default function PersonArchive({ kind, pid, data, onChanged }) {
  const p = data.person;
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { await peopleApi.post(`/${kind}/${pid}/${p.archived ? "restore" : "archive"}`, { reason }); toast.success(p.archived ? "Restored. They can sign in again." : "Archived. Their sign-in is turned off."); setReason(""); onChanged(); }
    catch (e) { toast.error(peopleErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-5" data-testid="person-archive">
      <p className="text-sm text-nex-silver">{p.archived ? `${p.name} is archived. Restoring turns their sign-in back on, and any required documents are sent again.`
        : `Archiving turns off ${p.name}'s sign-in and cancels documents still waiting for them. Signed copies, notes and history are kept.`}</p>
      <label className="block"><span className={labelCls}>Reason{p.archived ? " (optional)" : ""}</span>
        <input value={reason} onChange={(e) => setReason(e.target.value)} data-testid="person-archive-reason" className={inputCls} /></label>
      <GoldButton disabled={busy || (!p.archived && !reason.trim())} onClick={go} data-testid={p.archived ? "person-restore-btn" : "person-archive-btn"}>{p.archived ? "Restore" : "Archive"}</GoldButton>
      {!!data.log.length && <section className="space-y-2"><div className={labelCls}>History</div>
        <ul className="text-xs text-nex-muted space-y-1" data-testid="person-archive-log">{data.log.map((l) => (
          <li key={l.id}>{new Date(l.at).toLocaleString()} · {l.action} by {l.by?.name}{l.reason ? ` · ${l.reason}` : ""}</li>))}</ul></section>}
    </div>
  );
}
