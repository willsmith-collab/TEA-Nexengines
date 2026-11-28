import React, { useState } from "react";
import { FileLock2, FileText, Loader2, Pencil, Plus } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr, fmtDateTime as fmtWhen } from "@/lib/schApi";

const inp = "w-full bg-black/40 border border-white/15 rounded-sm p-2 text-[13px] text-slate-200 focus:outline-none focus:border-amber-300/60";

function EditBox({ value, onSave, onCancel, testid }) {
  const [v, setV] = useState(value);
  const [busy, setBusy] = useState(false);
  const save = async () => { setBusy(true); try { await onSave(v); } finally { setBusy(false); } };
  return (
    <div className="space-y-1.5">
      <textarea value={v} onChange={(e) => setV(e.target.value)} rows={4} data-testid={`${testid}-input`} className={inp} />
      <div className="flex gap-3">
        <button type="button" onClick={save} disabled={busy || !v.trim()} data-testid={`${testid}-save`} className="text-[11px] text-amber-300 hover:underline disabled:opacity-40">Save</button>
        {onCancel && <button type="button" onClick={onCancel} data-testid={`${testid}-cancel`} className="text-[11px] text-slate-500 hover:text-white">Cancel</button>}
      </div>
    </div>
  );
}

const openPdf = async (id) => {
  try { const b = await schApi.blob(`/comm/notes/${id}/pdf`); window.open(URL.createObjectURL(b), "_blank", "noopener"); } catch (e) { toast.error(schErr(e)); }
};

/** Smart Dispatch note card: a living draft (edit the note, add/edit entries) until Generate PDF locks it. */
export default function NoteDraft({ c, onChanged }) {
  const [edit, setEdit] = useState(null);
  const [busy, setBusy] = useState(false);
  const locked = !!c.finalized_at;
  const call = async (fn, ok) => { try { await fn(); if (ok) toast.success(ok); setEdit(null); onChanged(); } catch (e) { toast.error(schErr(e)); } };
  const finalize = async () => {
    if (!window.confirm("Generate the PDF? The note card will be locked and can't be edited after this.")) return;
    setBusy(true); await call(() => schApi.post(`/comm/notes/${c.id}/finalize`), "Note card finalized as a PDF"); setBusy(false);
  };
  return (
    <div data-testid="comm-note-draft" className="mt-2 space-y-3">
      <div className="flex items-center gap-2">
        <span data-testid="comm-note-status" className={`px-2 py-0.5 rounded-full font-mono text-[9px] uppercase tracking-[0.14em] border ${locked ? "border-emerald-400/50 text-emerald-200" : "border-amber-300/50 text-amber-200"}`}>
          {locked ? `Final · ${fmtWhen(c.finalized_at)} by ${c.finalized_by?.name}` : "Draft · still editable"}</span>
        {locked ? <button type="button" onClick={() => openPdf(c.id)} data-testid="comm-note-open-pdf" className="ml-auto inline-flex items-center gap-1 text-[11px] text-amber-300 hover:underline"><FileText className="h-3.5 w-3.5" /> Open PDF</button>
          : <button type="button" onClick={finalize} disabled={busy} data-testid="comm-note-generate-pdf" className="ml-auto inline-flex items-center gap-1 px-3 py-1 bg-amber-300 text-black text-[11px] font-semibold rounded-sm disabled:opacity-40">
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileLock2 className="h-3.5 w-3.5" />} Generate PDF</button>}
      </div>
      {edit === "note" ? <EditBox value={c.description || ""} testid="comm-note-edit" onCancel={() => setEdit(null)} onSave={(v) => call(() => schApi.patch(`/comm/notes/${c.id}`, { description: v }), "Note saved")} />
        : <div className="flex gap-2"><p data-testid="comm-note-content" className="flex-1 text-[13px] text-slate-300 whitespace-pre-wrap">{c.description || <span className="text-slate-500">No note yet</span>}</p>
          {!locked && <button type="button" onClick={() => setEdit("note")} data-testid="comm-note-edit-btn" className="self-start text-slate-500 hover:text-amber-300"><Pencil className="h-3.5 w-3.5" /></button>}</div>}
      <div className="space-y-2">
        <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-slate-500">Entries · {(c.entries || []).length}</p>
        {(c.entries || []).map((e) => (
          <div key={e.id} data-testid={`comm-note-entry-${e.id}`} className="border-l-2 border-amber-300/30 pl-3">
            <p className="text-[10px] text-slate-500">{fmtWhen(e.at)} · {e.by?.name}{e.edited_at ? ` · edited by ${e.edited_by?.name}` : ""}</p>
            {edit === e.id ? <EditBox value={e.body} testid={`comm-note-entry-edit-${e.id}`} onCancel={() => setEdit(null)} onSave={(v) => call(() => schApi.patch(`/comm/notes/${c.id}/entries/${e.id}`, { body: v }), "Entry saved")} />
              : <div className="flex gap-2"><p className="flex-1 text-[13px] text-slate-300 whitespace-pre-wrap">{e.body}</p>
                {!locked && <button type="button" onClick={() => setEdit(e.id)} data-testid={`comm-note-entry-edit-btn-${e.id}`} className="self-start text-slate-500 hover:text-amber-300"><Pencil className="h-3.5 w-3.5" /></button>}</div>}
          </div>
        ))}
        {!locked && (edit === "new" ? <EditBox value="" testid="comm-note-new-entry" onCancel={() => setEdit(null)} onSave={(v) => call(() => schApi.post(`/comm/notes/${c.id}/entries`, { body: v }), "Entry added")} />
          : <button type="button" onClick={() => setEdit("new")} data-testid="comm-note-add-entry" className="inline-flex items-center gap-1 text-[11px] text-amber-300 hover:underline"><Plus className="h-3 w-3" /> Add entry</button>)}
      </div>
    </div>
  );
}
