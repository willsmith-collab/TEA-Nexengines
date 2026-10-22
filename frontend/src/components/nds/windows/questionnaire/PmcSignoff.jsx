import React, { useState } from "react";
import { CheckCircle2, XCircle } from "lucide-react";
import { toast } from "sonner";
import { parApi, parErr } from "@/lib/partnerApi";
import { inputCls, labelCls, GoldButton, GhostButton } from "@/components/nds/windows/resident/ui";

function Row({ p, mine, onSign }) {
  const [form, setForm] = useState(null);
  const done = p.decision;
  return (
    <li data-testid={`q-pmc-${p.email}`} className="py-3 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex-1 min-w-[180px]"><div className="text-nex-silver font-medium">{p.name}</div><div className="text-xs text-nex-muted">{p.track}</div></div>
        {done ? <span data-testid={`q-pmc-${p.email}-decision`} className={`inline-flex items-center gap-1 text-sm ${done === "approve" ? "text-emerald-300" : "text-red-300"}`}>
          {done === "approve" ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}{done === "approve" ? "Approved" : "Rejected"} · {p.typed_name}</span>
          : <span className="text-xs text-nex-muted">Waiting</span>}
        {mine && !form && <GhostButton data-testid="q-pmc-open" onClick={() => setForm({ decision: done || "", typed_name: "", notes: p.notes || "" })}>{done ? "Change" : "Sign off"}</GhostButton>}
      </div>
      {p.notes && <p className="text-xs text-nex-muted">{p.notes}</p>}
      {form && (
        <div data-testid="q-pmc-form" className="p-3 border border-nex-gold/30 rounded-sm space-y-3">
          <div className="grid grid-cols-2 gap-2 max-w-xs">{[["approve", "Approve"], ["reject", "Reject"]].map(([v, l]) => (
            <button key={v} type="button" onClick={() => setForm({ ...form, decision: v })} data-testid={`q-pmc-${v}`} className={`px-3 py-2 rounded-sm border text-sm ${form.decision === v ? (v === "approve" ? "border-emerald-400 text-emerald-300 bg-emerald-500/10" : "border-red-400 text-red-300 bg-red-500/10") : "border-white/10 text-nex-silver"}`}>{l}</button>))}</div>
          <div><label className={labelCls}>Recommendation / notes</label><textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} data-testid="q-pmc-notes" className={inputCls} /></div>
          <div><label className={labelCls}>Type your full name to sign</label><input value={form.typed_name} onChange={(e) => setForm({ ...form, typed_name: e.target.value })} data-testid="q-pmc-name" className={inputCls} /></div>
          <div className="flex gap-2"><GoldButton data-testid="q-pmc-save" disabled={!form.decision || form.typed_name.trim().length < 2} onClick={async () => { if (await onSign(form)) setForm(null); }}>Sign</GoldButton><GhostButton onClick={() => setForm(null)}>Cancel</GhostButton></div>
        </div>
      )}
    </li>
  );
}

/** Section 8 — PMC admissions decision matrix (staff only). */
export function PmcSignoff({ q, onChange, canNotes }) {
  const [notes, setNotes] = useState(q.pmc_final_notes || "");
  const sign = async (form) => {
    try { onChange(await parApi.put(`/questionnaires/${q.id}/pmc`, form)); toast.success("Sign-off saved"); return true; } catch (e) { toast.error(parErr(e)); return false; }
  };
  const saveNotes = async () => { try { onChange(await parApi.put(`/questionnaires/${q.id}/pmc-notes`, { notes })); toast.success("Notes saved"); } catch (e) { toast.error(parErr(e)); } };
  return (
    <section data-testid="q-pmc" className="space-y-3">
      <p className="text-xs text-nex-muted">Internal T.E.A. PMC governance sign-off. Each PMC lead approves or rejects with a typed signature.</p>
      {q.status !== "submitted" ? <p className="text-sm text-nex-muted">Available once the questionnaire is submitted.</p> : (
        <ul className="divide-y divide-white/5">{q.pmc.map((p) => <Row key={p.email} p={p} mine={q.can_pmc && p.email === q.me_email} onSign={sign} />)}</ul>)}
      <div className="space-y-2">
        <label className={labelCls}>Final PMC action · reason for rejection / conditional acceptance notes</label>
        <textarea rows={3} disabled={!canNotes} value={notes} onChange={(e) => setNotes(e.target.value)} data-testid="q-pmc-final" className={inputCls} />
        {canNotes && <GoldButton data-testid="q-pmc-final-save" onClick={saveNotes}>Save notes</GoldButton>}
      </div>
    </section>
  );
}
