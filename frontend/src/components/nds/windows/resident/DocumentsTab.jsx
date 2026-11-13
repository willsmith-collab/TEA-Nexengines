import React, { useEffect, useRef, useState } from "react";
import { Archive, Download, ExternalLink, FileText, Loader2, Pencil, RotateCcw, ShieldAlert, Upload } from "lucide-react";
import { reApi, errMsg, fmtDateTime, pretty, saveBlob } from "@/lib/residentApi";
import SignedDocs from "./SignedDocs";
import { DocPreview } from "./DocPreview";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { inputCls, GoldButton, GhostButton, Pill, Empty, ErrorLine, EditToggle } from "./ui";

export default function DocumentsTab({ resident, manage = false, onChanged }) {
  const isSuper = useIsSuper();
  const [data, setData] = useState({ documents: null, types: [], phi_types: [], can_view_phi: false, active_count: 0 });
  const [type, setType] = useState("other");
  const [label, setLabel] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [filter, setFilter] = useState("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const fileRef = useRef(null);

  const load = () => reApi.get("/documents", { resident_id: resident.id }).then(setData).catch((e) => setError(errMsg(e)));
  useEffect(() => { load(); }, [resident.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const upload = async (file) => {
    if (!file) return;
    setBusy(true); setError(null);
    const form = new FormData();
    form.append("resident_id", resident.id); form.append("document_type", type); form.append("label", label); form.append("file", file);
    try { await reApi.upload(form); setLabel(""); load(); } catch (e) { setError(errMsg(e)); }
    finally { setBusy(false); if (fileRef.current) fileRef.current.value = ""; }
  };
  const [preview, setPreview] = useState(null);
  const open = (d) => setPreview(d);
  const [editing, setEditing] = useState(false);
  const [edit, setEdit] = useState(null);
  const saveEdit = async () => {
    setError(null);
    try { await reApi.patch(`/documents/${edit.id}`, { label: edit.label, document_type: edit.document_type, is_phi: edit.is_phi }); setEdit(null); load(); } catch (e) { setError(errMsg(e)); }
  };
  const move = async (d, action) => { try { await reApi.patch(`/documents/${d.id}/${action}`); load(); } catch (e) { setError(errMsg(e)); } };
  const types = data.types.filter((t) => data.can_view_phi || !data.phi_types.includes(t));
  const visible = (data.documents || []).filter((d) => showArchived || d.status !== "archived");
  const counts = visible.reduce((a, d) => ({ ...a, [d.document_type]: (a[d.document_type] || 0) + 1 }), {});
  const docs = visible.filter((d) => filter === "all" || d.document_type === filter);
  const chip = (id, text, n) => (
    <button key={id} type="button" onClick={() => setFilter(id)} data-testid={`documents-filter-${id}`}
      className={`font-mono text-[10px] uppercase tracking-wider px-2.5 py-1 rounded-full border transition-colors ${filter === id ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`}>
      {text} · {n}
    </button>
  );

  return (
    <div data-testid="documents-tab" className="space-y-4">
      <DocPreview doc={preview} onClose={() => setPreview(null)} />
      {!manage && <SignedDocs resident={resident} onChanged={onChanged} />}
      {!manage && <h4 className="font-mono text-[10px] uppercase tracking-wider text-nex-muted">Uploaded files</h4>}
      {!manage && data.can_edit && <EditToggle editing={editing} setEditing={(v) => { setEditing(v); setEdit(null); }} label="Edit documents" testId="documents" />}
      {!manage && (
        <div className="flex items-center gap-2">
          <p data-testid="documents-readonly-note" className="text-[11px] text-nex-muted">Upload in Document Engine → Resident Files · archive from the Archive card · {data.active_count} active</p>
          <label className="ml-auto text-[11px] text-nex-muted inline-flex items-center gap-1.5"><input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} data-testid="documents-show-archived" /> Show archived</label>
        </div>
      )}
      {manage && <div className="p-3 border border-white/10 rounded-sm flex flex-wrap items-center gap-2">
        <select data-testid="document-input-type" value={type} onChange={(e) => setType(e.target.value)} className={`${inputCls} !w-auto`}>
          {types.map((k) => <option key={k} value={k}>{pretty(k)}{data.phi_types.includes(k) ? " (PHI)" : ""}</option>)}
        </select>
        <input data-testid="document-input-label" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Label (optional)" className={`${inputCls} !w-48`} />
        <input ref={fileRef} data-testid="document-input-file" type="file" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />
        <GoldButton data-testid="document-upload" onClick={() => fileRef.current?.click()} disabled={busy}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Upload className="h-3 w-3" />} Upload file
        </GoldButton>
        <span data-testid="documents-active-count" className="text-[11px] text-nex-muted">{data.active_count} active · max 25 MB</span>
        <label className="ml-auto text-[11px] text-nex-muted inline-flex items-center gap-1.5"><input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} data-testid="documents-show-archived" /> Show archived</label>
        <div className="w-full"><ErrorLine testId="document-error">{error}</ErrorLine></div>
      </div>}
      {!manage && <ErrorLine testId="document-error">{error}</ErrorLine>}
      {visible.length > 0 && (
        <div data-testid="documents-filters" className="flex flex-wrap gap-1.5">
          {chip("all", "All", visible.length)}
          {Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([t, n]) => chip(t, pretty(t), n))}
        </div>
      )}
      {data.documents && !docs.length ? <Empty testId="documents-empty">No documents yet.</Empty> : (
        <ul className="divide-y divide-white/5 border border-white/5 rounded-sm">
          {docs.map((d) => (edit?.id === d.id ? (
            <li key={d.id} data-testid={`document-edit-${d.id}`} className="px-3 py-2 flex flex-wrap items-center gap-2 text-sm bg-nex-gold/5">
              <input data-testid={`document-edit-label-${d.id}`} value={edit.label} onChange={(e) => setEdit({ ...edit, label: e.target.value })} placeholder="Name" className={`${inputCls} basis-full sm:basis-auto sm:flex-1 sm:min-w-[10rem]`} />
              <select data-testid={`document-edit-type-${d.id}`} value={edit.document_type} onChange={(e) => setEdit({ ...edit, document_type: e.target.value })} className={`${inputCls} !w-auto`}>
                {[...new Set([...types, d.document_type])].map((k) => <option key={k} value={k}>{pretty(k)}{data.phi_types.includes(k) ? " (PHI)" : ""}</option>)}
              </select>
              <label className="inline-flex items-center gap-1.5 text-[11px] text-nex-muted"><input type="checkbox" data-testid={`document-edit-phi-${d.id}`} checked={edit.is_phi || data.phi_types.includes(edit.document_type)} disabled={data.phi_types.includes(edit.document_type) || !data.can_view_phi} onChange={(e) => setEdit({ ...edit, is_phi: e.target.checked })} /> Private health (PHI)</label>
              <GhostButton data-testid={`document-edit-cancel-${d.id}`} onClick={() => setEdit(null)}>Cancel</GhostButton>
              <GoldButton data-testid={`document-edit-save-${d.id}`} onClick={saveEdit} disabled={!edit.label.trim()}>Save</GoldButton>
            </li>
          ) : (
            <li key={d.id} data-testid={`document-${d.id}`} className="px-3 py-2 flex items-center gap-3 text-sm">
              <FileText className="h-4 w-4 text-nex-gold shrink-0" />
              <button type="button" onClick={() => open(d)} data-testid={`document-name-${d.id}`} className="truncate flex-1 text-left text-nex-silver hover:text-nex-gold hover:underline">{d.label || d.file_name}</button>
              {d.is_phi && <Pill tone="red" data-testid={`document-phi-${d.id}`}><ShieldAlert className="h-3 w-3 mr-1" />PHI</Pill>}
              <Pill tone="dim">{pretty(d.document_type)}</Pill>
              <Pill tone={d.status === "archived" ? "dim" : "green"} data-testid={`document-status-${d.id}`}>{d.status}</Pill>
              <span className="text-[11px] text-nex-muted whitespace-nowrap hidden sm:inline">{fmtDateTime(d.uploaded_at)}</span>
              {editing && <GhostButton data-testid={`document-edit-open-${d.id}`} onClick={() => setEdit({ id: d.id, label: d.label || d.file_name || "", document_type: d.document_type, is_phi: !!d.is_phi })} className="!px-1.5" aria-label="Edit document"><Pencil className="h-3 w-3" /></GhostButton>}
              <GhostButton data-testid={`document-open-${d.id}`} onClick={() => open(d)} className="!px-1.5" aria-label="Open document"><ExternalLink className="h-3 w-3" /></GhostButton>
              <GhostButton data-testid={`document-download-${d.id}`} onClick={() => reApi.fileBlob(d.id).then((b) => saveBlob(b, d.file_name || `${d.label || "document"}`)).catch((e) => setError(errMsg(e)))} className="!px-1.5" aria-label="Download document"><Download className="h-3 w-3" /></GhostButton>
            </li>
          )))}
        </ul>
      )}
    </div>
  );
}
