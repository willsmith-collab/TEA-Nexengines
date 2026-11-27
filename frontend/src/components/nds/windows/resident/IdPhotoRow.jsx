import React, { useEffect, useState } from "react";
import { IdCard, Loader2, Lock } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { reApi, errMsg, fmtDateTime } from "@/lib/residentApi";
import { labelCls } from "./ui";

/** The ID the resident uploaded in their portal: tap to pop it up. Each opening is logged. */
export function IdPhotoRow({ resident }) {
  const [info, setInfo] = useState(null);
  const [url, setUrl] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  useEffect(() => { setInfo(null); reApi.get(`/documents/resident-id/${resident.id}`).then(setInfo).catch(() => setInfo({ has_id: false })); }, [resident.id]);
  useEffect(() => () => url && URL.revokeObjectURL(url), [url]);
  const open = async () => {
    setBusy(true); setErr(null);
    try { const b = await reApi.fileBlob(info.document.id); setUrl(URL.createObjectURL(b)); window.dispatchEvent(new CustomEvent("resident:pii-viewed", { detail: { id: resident.id } })); }
    catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  };
  const doc = info?.document;
  const pdf = doc?.content_type === "application/pdf";
  return (
    <div className="p-3 border border-white/5 rounded-sm bg-white/[0.02]" data-testid="profile-id-photo">
      <div className={labelCls}>Photo ID (from their portal)</div>
      {!info ? <Loader2 className="h-3.5 w-3.5 animate-spin text-nex-muted" /> : !info.has_id ? (
        <span data-testid="profile-id-none" className="text-nex-muted text-sm">Not uploaded yet</span>
      ) : !info.can_view ? (
        <span data-testid="profile-id-locked" className="inline-flex items-center gap-1 text-nex-muted text-sm"><Lock className="h-3 w-3" /> On file · needs the date of birth & SSN permission</span>
      ) : (
        <button type="button" onClick={open} disabled={busy} data-testid="profile-id-open" className="inline-flex items-center gap-2 text-sm text-nex-gold hover:underline disabled:opacity-50">
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <IdCard className="h-4 w-4" />} View ID
          <span className="text-[10px] text-nex-muted no-underline">uploaded {fmtDateTime(doc.uploaded_at)}</span>
        </button>
      )}
      {err && <div data-testid="profile-id-error" className="text-[11px] text-red-300 mt-1">{err}</div>}
      <Dialog open={!!url} onOpenChange={(o) => !o && setUrl(null)}>
        <DialogContent data-testid="profile-id-dialog" className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>{resident.first_name} {resident.last_name} · Photo ID</DialogTitle>
            <DialogDescription>Uploaded by the resident from their portal. This view is recorded in the audit log.</DialogDescription>
          </DialogHeader>
          {url && (pdf ? <iframe title="Photo ID" src={url} className="w-full h-[70vh] bg-white" data-testid="profile-id-pdf" />
            : <img src={url} alt="Resident photo ID" className="w-full max-h-[70vh] object-contain" data-testid="profile-id-image" />)}
        </DialogContent>
      </Dialog>
    </div>
  );
}
