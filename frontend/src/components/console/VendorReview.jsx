import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiClient, formatApiError } from "@/lib/auth";
import { Btn, Modal, inputCls } from "./kit";

const money = (n) => `$${Number(n || 0).toFixed(2)}`;

const Row = ({ kind, x, onDone }) => {
  const [back, setBack] = useState(false);
  const [note, setNote] = useState("");
  const act = async (action) => {
    try { await apiClient.post(`/cv/admin/${kind}/${x.id}/review`, { action, note: action === "return" ? note : "" }); toast.success(action === "approve" ? "Approved" : "Sent back"); setBack(false); onDone(); } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <tr className="border-t border-white/5" data-testid={`cv-review-${kind}-${x.id}`}>
      <td className="p-2">{x.company}</td><td className="p-2">{x.resident_name}</td>
      <td className="p-2">{kind === "hours" ? `${x.date} · ${x.hours} h` : `${x.period_start} → ${x.period_end} · ${money(x.amount)}`}</td>
      <td className="p-2 text-white/50 max-w-[220px] truncate">{x.notes || x.description}</td>
      <td className="p-2 text-right whitespace-nowrap">{x.status === "submitted" ? <><Btn className="mr-1" data-testid={`cv-approve-${x.id}`} onClick={() => act("approve")}>Approve</Btn><Btn tone="red" data-testid={`cv-return-${x.id}`} onClick={() => setBack(true)}>Send back</Btn></> : <span className="text-[11px] text-white/50">{x.status}</span>}
        {back && <Modal open onClose={() => setBack(false)} title="Send back to the vendor" testId={`cv-return-dialog-${x.id}`}>
          <div className="space-y-3 text-left"><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why are you sending it back?" data-testid={`cv-return-note-${x.id}`} className={inputCls} />
            <div className="flex justify-end gap-2"><Btn tone="muted" onClick={() => setBack(false)}>Cancel</Btn><Btn tone="red" disabled={!note.trim()} data-testid={`cv-return-confirm-${x.id}`} onClick={() => act("return")}>Send back</Btn></div></div>
        </Modal>}</td>
    </tr>
  );
};

/** Staff review list for vendor hours and invoices. Nothing reaches Finance from here. */
export const VendorReview = () => {
  const [st, setSt] = useState("submitted");
  const [d, setD] = useState({ hours: [], invoices: [] });
  const load = useCallback(() => apiClient.get("/cv/admin/submissions", { params: { status: st } }).then(({ data }) => setD(data)).catch(() => {}), [st]);
  useEffect(() => { load(); }, [load]);
  const table = (kind, rows) => (
    <div className="border border-white/10 overflow-x-auto"><table className="w-full text-xs">
      <thead className="text-white/40 font-mono uppercase text-[10px]"><tr><th className="p-2 text-left">Vendor</th><th className="p-2 text-left">Worker</th><th className="p-2 text-left">{kind === "hours" ? "Hours" : "Invoice"}</th><th className="p-2 text-left">Notes</th><th /></tr></thead>
      <tbody>{rows.map((x) => <Row key={x.id} kind={kind} x={x} onDone={load} />)}{!rows.length && <tr><td colSpan={5} className="p-3 text-white/40">Nothing here.</td></tr>}</tbody></table></div>
  );
  return (
    <div className="space-y-3" data-testid="cv-review">
      <div className="flex items-center gap-2"><span className="font-mono text-[10px] tracking-[0.2em] uppercase text-white/50">Review hours &amp; invoices</span>
        {["submitted", "approved", "returned", "all"].map((k) => <button key={k} type="button" onClick={() => setSt(k)} data-testid={`cv-review-filter-${k}`} className={`px-2 py-0.5 text-[10px] font-mono uppercase border rounded-sm ${st === k ? "border-[#d4a017] text-[#d4a017]" : "border-white/10 text-white/50"}`}>{k === "submitted" ? "waiting" : k}</button>)}</div>
      <div className="text-[11px] text-white/40">Hours</div>{table("hours", d.hours)}
      <div className="text-[11px] text-white/40">Invoices</div>{table("invoices", d.invoices)}
    </div>
  );
};
