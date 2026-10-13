import React, { useEffect, useRef, useState } from "react";
import { FileText, Upload, Trash2, Loader2, ExternalLink } from "lucide-react";
import { reApi, errMsg, fmtDateTime, pretty } from "@/lib/residentApi";
import { inputCls, GoldButton, GhostButton, Pill, Empty, ErrorLine } from "./ui";

export default function DocumentsTab({ resident }) {
  const [data, setData] = useState({ documents: null, kinds: [] });
  const [kind, setKind] = useState("other");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const fileRef = useRef(null);

  const load = () => reApi.get("/documents", { resident_id: resident.id }).then(setData).catch((e) => setError(errMsg(e)));
  useEffect(() => { load(); }, [resident.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const upload = async (file) => {
    if (!file) return;
    setBusy(true); setError(null);
    const form = new FormData();
    form.append("resident_id", resident.id); form.append("kind", kind); form.append("file", file);
    try { await reApi.upload(form); load(); } catch (e) { setError(errMsg(e)); }
    finally { setBusy(false); if (fileRef.current) fileRef.current.value = ""; }
  };
  const open = async (d) => {
    const url = URL.createObjectURL(await reApi.fileBlob(d.id));
    window.open(url, "_blank", "noopener");
  };
  const remove = async (id) => { await reApi.del(`/documents/${id}`); load(); };

  return (
    <div data-testid="documents-tab" className="space-y-4">
      <div className="p-3 border border-white/10 rounded-sm flex flex-wrap items-center gap-2">
        <select data-testid="document-input-kind" value={kind} onChange={(e) => setKind(e.target.value)} className={`${inputCls} !w-auto`}>
          {data.kinds.map((k) => <option key={k} value={k}>{pretty(k)}</option>)}
        </select>
        <input ref={fileRef} data-testid="document-input-file" type="file" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />
        <GoldButton data-testid="document-upload" onClick={() => fileRef.current?.click()} disabled={busy}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Upload className="h-3 w-3" />} Upload file
        </GoldButton>
        <span className="text-[11px] text-nex-muted">Max 25 MB</span>
        <div className="w-full"><ErrorLine testId="document-error">{error}</ErrorLine></div>
      </div>
      {data.documents && !data.documents.length ? <Empty testId="documents-empty">No documents yet.</Empty> : (
        <ul className="divide-y divide-white/5 border border-white/5 rounded-sm">
          {(data.documents || []).map((d) => (
            <li key={d.id} data-testid={`document-${d.id}`} className="px-3 py-2 flex items-center gap-3 text-sm">
              <FileText className="h-4 w-4 text-nex-gold shrink-0" />
              <span className="truncate flex-1 text-nex-silver">{d.file_name}</span>
              <Pill tone="dim">{pretty(d.kind)}</Pill>
              <span className="text-[11px] text-nex-muted whitespace-nowrap hidden sm:inline">{fmtDateTime(d.uploaded_at)}</span>
              <GhostButton data-testid={`document-open-${d.id}`} onClick={() => open(d)} className="!px-1.5" aria-label="Open document"><ExternalLink className="h-3 w-3" /></GhostButton>
              <GhostButton data-testid={`document-delete-${d.id}`} onClick={() => remove(d.id)} className="!px-1.5" aria-label="Delete document"><Trash2 className="h-3 w-3" /></GhostButton>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
