import React, { useEffect, useState } from "react";
import { Archive, FileText, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import { peopleApi, peopleErr } from "@/lib/peopleApi";
import PersonDocs from "@/components/nds/windows/people/PersonDocs";
import { Btn, Field, Modal, inputCls } from "./kit";

/** Accounts row: what this person has signed and what's still waiting. */
export const DocsButton = ({ kind, id, name }) => {
  const [open, setOpen] = useState(false);
  return <>
    <Btn tone="muted" className="mr-2" data-testid={`acct-docs-${id}`} onClick={() => setOpen(true)}><FileText size={12} /> Documents</Btn>
    {open && <Modal open onClose={() => setOpen(false)} title={`${name} · documents`} testId={`acct-docs-modal-${id}`}>
      <PersonDocs kind={kind} pid={id} data={{ person: { name } }} onChanged={() => {}} /></Modal>}
  </>;
};

/** Accounts row: archive (hidden from every list, sign-in off, waiting documents cancelled) or restore. Never for Super Admins. */
export const ArchiveButton = ({ kind, id, name, archived, onDone, ctl }) => {
  const [own, setOwn] = useState(false);
  const [open, setOpen] = ctl ? [ctl.open, ctl.setOpen] : [own, setOwn];
  const [reason, setReason] = useState("");
  const [reasons, setReasons] = useState([]);
  const [busy, setBusy] = useState(false);
  const res = kind === "resident";
  useEffect(() => { if (open && res && !reasons.length) apiClient.get("/re/residents/archive/reasons").then(({ data }) => setReasons(data.reasons)).catch(() => {}); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const go = async () => {
    setBusy(true);
    try {
      if (res) await apiClient.post(`/re/residents/${id}/${archived ? "unarchive" : "archive"}`, archived ? {} : { reason });
      else await peopleApi.post(`/${kind}/${id}/${archived ? "restore" : "archive"}`, { reason });
      toast.success(archived ? `${name} restored` : `${name} archived and hidden`); setOpen(false); setReason(""); onDone();
    } catch (e) { toast.error(res ? formatApiError(e) : peopleErr(e)); } finally { setBusy(false); }
  };
  return <>
    {!ctl && <Btn tone={archived ? "gold" : "red"} className="mr-2" data-testid={`acct-${archived ? "restore" : "archive"}-${id}`} onClick={() => setOpen(true)}>
      {archived ? <><RotateCcw size={12} /> Restore</> : <><Archive size={12} /> Archive</>}</Btn>}
    {open && <Modal open onClose={() => setOpen(false)} title={`${archived ? "Restore" : "Archive"} ${name}`} testId={`acct-archive-modal-${id}`}>
      <div className="space-y-4">
        <p className="text-sm text-white/70">{archived ? "They show up in lists again and can sign in." : "They're hidden from every list, can't sign in, and documents still waiting for them are cancelled. Signed copies, notes and history are kept, and you can restore them any time."}</p>
        {!archived && <Field label="Reason">{res
          ? <select value={reason} onChange={(e) => setReason(e.target.value)} data-testid="acct-archive-reason" className={inputCls}><option value="">Pick a reason…</option>{reasons.map((r) => <option key={r.key} value={r.key} className="bg-[#0B0F19]">{r.label}</option>)}</select>
          : <input value={reason} onChange={(e) => setReason(e.target.value)} data-testid="acct-archive-reason" className={inputCls} placeholder="Why are they being archived?" />}</Field>}
        <Btn tone={archived ? "gold" : "red"} disabled={busy || (!archived && !reason.trim())} onClick={go} data-testid="acct-archive-confirm">{archived ? "Restore" : "Archive"}</Btn>
      </div></Modal>}
  </>;
};

/** "Show archived" switch for an Accounts tab. */
export const ArchivedToggle = ({ on, set, count, testId }) => (
  <label className="inline-flex items-center gap-2 text-xs text-white/60 cursor-pointer"><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} data-testid={testId} className="accent-amber-400" />
    Show archived{count ? ` (${count})` : ""}</label>
);
