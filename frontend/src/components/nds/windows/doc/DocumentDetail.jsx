import React, { useState } from "react";
import { ArrowLeft, FileText } from "lucide-react";
import { toast } from "sonner";
import { DOC_CHIP, docApi, docErr } from "@/lib/docApi";
import { btnGold, btnGreen, btnRed, field, when } from "@/components/nds/windows/finance/parts";
import { DocBody, History, StatusChip } from "@/components/nds/windows/doc/parts";

/** Void with a required reason (SA only). Shared by the generator and the vault. */
export function VoidBox({ docId, onDone, prefix }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const run = async () => {
    try { await docApi.post(`/documents/${docId}/void`, { reason }); toast.success("Document voided"); setOpen(false); onDone(); } catch (e) { toast.error(docErr(e)); }
  };
  if (!open) return <button type="button" onClick={() => setOpen(true)} data-testid={`${prefix}-void`} className={btnRed}>Void</button>;
  return (
    <span className="inline-flex gap-2 items-center">
      <input data-testid={`${prefix}-void-reason`} className={field} placeholder="Reason (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="button" disabled={!reason.trim()} onClick={run} data-testid={`${prefix}-void-confirm`} className={btnRed}>Confirm void</button>
    </span>
  );
}

export default function DocumentDetail({ rec, pmc, sa, onBack, onChanged }) {
  const editable = ["draft", "review"].includes(rec.status);
  const [text, setText] = useState(rec.edited_content || rec.ai_draft);
  const [showAi, setShowAi] = useState(false);
  const [busy, setBusy] = useState("");
  const act = async (key, fn, msg) => {
    setBusy(key);
    try { await fn(); toast.success(msg); onChanged(); } catch (e) { toast.error(docErr(e)); } finally { setBusy(""); }
  };
  const dirty = text !== (rec.edited_content || rec.ai_draft);
  return (
    <div data-testid="doc-gen-detail" className="p-5 space-y-4">
      <button type="button" onClick={onBack} data-testid="doc-gen-back" className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold"><ArrowLeft className="h-3 w-3" /> All documents</button>
      <div className="flex flex-wrap items-center gap-3">
        <h3 data-testid="doc-gen-detail-title" className="text-lg text-nex-silver font-semibold">{rec.title}</h3>
        <StatusChip map={DOC_CHIP} status={rec.status} testid="doc-gen-detail-status" />
        <span className="text-xs text-nex-muted">{rec.document_type} · by {rec.created_by?.name} · {when(rec.created_at)}</span>
      </div>
      <div className="flex flex-wrap gap-2">
        {rec.status === "draft" && <button type="button" disabled={!!busy} onClick={() => act("regen", () => docApi.post(`/documents/${rec.id}/regenerate`), "Draft regenerated")} data-testid="doc-gen-regenerate" className={btnGold}>{busy === "regen" ? "Regenerating…" : "Regenerate"}</button>}
        {rec.status === "draft" && <button type="button" disabled={!!busy} onClick={() => act("review", () => docApi.post(`/documents/${rec.id}/review`), "Sent for review")} data-testid="doc-gen-review" className={btnGold}>Send for review</button>}
        {pmc && editable && <button type="button" disabled={!!busy || dirty} onClick={() => act("final", () => docApi.post(`/documents/${rec.id}/finalize`), "Finalized · PDF stored")} data-testid="doc-gen-finalize" className={btnGreen} title={dirty ? "Save your edits first" : ""}>{busy === "final" ? "Finalizing…" : "Finalize"}</button>}
        {rec.pdf_url && <button type="button" onClick={() => docApi.openPdf(`/documents/${rec.id}/pdf`).catch((e) => toast.error(docErr(e)))} data-testid="doc-gen-pdf" className={`${btnGold} inline-flex items-center gap-1`}><FileText className="h-3 w-3" /> PDF</button>}
        {sa && rec.status !== "voided" && <VoidBox docId={rec.id} onDone={onChanged} prefix="doc-gen" />}
      </div>
      {rec.void_reason && <p data-testid="doc-gen-void-reason" className="text-sm text-red-300">Voided: {rec.void_reason}</p>}
      {editable && pmc ? (
        <div className="space-y-2">
          <textarea data-testid="doc-gen-editor" rows={16} className={`${field} w-full font-mono text-xs leading-relaxed`} value={text} onChange={(e) => setText(e.target.value)} />
          <button type="button" disabled={!dirty || !!busy} onClick={() => act("save", () => docApi.put(`/documents/${rec.id}/content`, { edited_content: text }), "Edits saved")} data-testid="doc-gen-save" className={btnGold}>Save edits</button>
        </div>
      ) : <DocBody text={rec.final_content || rec.edited_content || rec.ai_draft} testid="doc-gen-content" />}
      {rec.edited_content && <button type="button" onClick={() => setShowAi((v) => !v)} data-testid="doc-gen-toggle-ai" className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-muted hover:text-nex-gold">{showAi ? "Hide" : "Show"} original AI draft</button>}
      {showAi && <DocBody text={rec.ai_draft} testid="doc-gen-ai-draft" />}
      <History rec={rec} testid="doc-gen-history" />
    </div>
  );
}
