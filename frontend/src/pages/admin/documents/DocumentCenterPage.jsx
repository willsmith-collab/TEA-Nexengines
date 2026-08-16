import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiClient, formatApiError, API } from "@/lib/auth";
import NexWordmark from "@/components/NexWordmark";
import { KindIcon, KindBadge, fmtBytes, KIND_META } from "./kindMeta";
import { ArrowLeft, Upload, Search, Loader2, Trash2, Download, FileText, ExternalLink } from "lucide-react";
import { toast } from "sonner";

const ACCEPT = ".pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,.md";

const DocumentCenterPage = () => {
  const [items, setItems] = useState([]);
  const [contacts, setContacts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  // Upload form
  const [contactId, setContactId] = useState("");
  const [note, setNote] = useState("");
  const fileRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      if (kind) params.set("kind", kind);
      if (search.trim()) params.set("search", search.trim());
      const { data } = await apiClient.get(`/documents?${params.toString()}`);
      setItems(data.items);
    } catch (err) { toast.error(formatApiError(err)); }
    finally { setLoading(false); }
  }, [kind, search]);

  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);

  useEffect(() => {
    (async () => {
      try {
        const { data } = await apiClient.get("/crm/contacts?limit=500");
        setContacts(data.items);
      } catch { /* ignore */ }
    })();
  }, []);

  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (contactId) fd.append("contact_id", contactId);
      if (note.trim()) fd.append("note", note.trim());
      const { data } = await apiClient.post("/documents/upload", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      toast.success(`Uploaded ${data.document.original_filename}`);
      setNote("");
      if (fileRef.current) fileRef.current.value = "";
      await load();
    } catch (err) { toast.error(formatApiError(err)); }
    finally { setBusy(false); }
  };

  const remove = async (id) => {
    if (!window.confirm("Delete this document?")) return;
    try {
      await apiClient.delete(`/documents/${id}`);
      toast.success("Deleted");
      await load();
    } catch (err) { toast.error(formatApiError(err)); }
  };

  const openDoc = (id) => {
    const token = localStorage.getItem("nex_token");
    window.open(`${API}/documents/${id}/download?auth=${encodeURIComponent(token)}`, "_blank", "noopener");
  };

  const handleDrop = (e) => {
    e.preventDefault(); setDragOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f) upload(f);
  };

  return (
    <div className="min-h-screen bg-[#0B0F19]">
      <div className="border-b border-nex-border bg-black/40 backdrop-blur">
        <div className="max-w-[1400px] mx-auto px-6 lg:px-10 py-4 flex items-center gap-3">
          <Link to="/admin" className="flex items-center gap-2 text-nex-chrome hover:text-nex-gold">
            <ArrowLeft size={14} /> <NexWordmark size="text-xl" />
          </Link>
          <span className="mono-body text-[10px] tracking-[0.25em] uppercase text-nex-gold">// DOCUMENTS</span>
        </div>
      </div>

      <div className="max-w-[1400px] mx-auto px-6 lg:px-10 py-8">
        <div className="mb-6">
          <div className="mono-label mb-2">// FILE VAULT</div>
          <h1 className="serif-head text-3xl">Document Center</h1>
          <p className="text-nex-chrome mt-1 text-sm">
            PDFs, Word docs, Excel sheets, CSVs — persistent object storage · optionally attach to any Contact
          </p>
        </div>

        {/* UPLOAD */}
        <div
          className={`card-industrial corner-tick p-6 mb-6 transition ${dragOver ? "border-nex-gold bg-nex-gold/5" : ""}`}
          data-testid="upload-block"
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
        >
          <div className="flex items-center gap-2 mb-4">
            <Upload size={16} className="text-nex-gold" />
            <div className="mono-label">// UPLOAD</div>
          </div>
          <div className="grid md:grid-cols-[1fr_1fr_auto] gap-3 items-start">
            <select value={contactId} onChange={e => setContactId(e.target.value)} className="input-industrial" data-testid="upload-contact">
              <option value="">— No contact / general —</option>
              {contacts.map(c => <option key={c.id} value={c.id}>{c.full_name}{c.business_name ? ` · ${c.business_name}` : ""}</option>)}
            </select>
            <input value={note} onChange={e => setNote(e.target.value)} placeholder="Note (optional)" className="input-industrial" data-testid="upload-note" />
            <button
              onClick={() => fileRef.current?.click()}
              disabled={busy}
              className="tick-btn-primary text-xs !py-2 !px-4 justify-center"
              data-testid="pick-file-btn"
            >
              {busy ? <><Loader2 size={13} className="animate-spin" /> Uploading</> : <><Upload size={13} /> Pick file</>}
            </button>
            <input
              ref={fileRef}
              type="file"
              accept={ACCEPT}
              onChange={e => upload(e.target.files?.[0])}
              className="hidden"
              data-testid="file-input"
            />
          </div>
          <div className="mono-body text-[10px] text-nex-muted mt-3 text-center">
            or drag & drop · max 25 MB · accepts PDF · Word · Excel · CSV · Text
          </div>
        </div>

        {/* FILTERS */}
        <div className="grid md:grid-cols-3 gap-3 mb-4" data-testid="doc-filters">
          <div className="relative md:col-span-2">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-nex-muted" />
            <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search filename or note" className="input-industrial !pl-9" data-testid="doc-search" />
          </div>
          <select value={kind} onChange={e => setKind(e.target.value)} className="input-industrial" data-testid="kind-filter">
            <option value="">All file types</option>
            {Object.entries(KIND_META).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
          </select>
        </div>

        {/* LIST */}
        <div className="card-industrial corner-tick overflow-hidden" data-testid="doc-list">
          {loading ? (
            <div className="text-center py-16"><Loader2 className="animate-spin text-nex-gold mx-auto" /></div>
          ) : items.length === 0 ? (
            <div className="text-center py-16 text-nex-chrome text-sm">
              <FileText className="text-nex-muted mx-auto mb-3" size={28} />
              No documents yet. Drop a file above to get started.
            </div>
          ) : (
            <div className="divide-y divide-nex-border/40">
              {items.map(d => (
                <div key={d.id} className="flex items-center gap-4 p-4 hover:bg-white/[0.02]" data-testid={`doc-row-${d.id}`}>
                  <KindIcon kind={d.kind} />
                  <div className="flex-1 min-w-0">
                    <div className="text-nex-silver truncate">{d.original_filename}</div>
                    <div className="mono-body text-[10px] text-nex-muted mt-1 flex flex-wrap gap-2">
                      <span>{fmtBytes(d.size)}</span>
                      <span>·</span>
                      <span>{new Date(d.created_at).toLocaleDateString()}</span>
                      <span>·</span>
                      <span>{d.uploaded_by}</span>
                      {d.contact && (
                        <>
                          <span>·</span>
                          <Link to={`/admin/contacts/${d.contact.id}`} className="text-nex-gold hover:text-nex-silver">
                            {d.contact.full_name}{d.contact.business_name ? ` · ${d.contact.business_name}` : ""}
                          </Link>
                        </>
                      )}
                    </div>
                    {d.note && <div className="text-nex-chrome text-xs mt-1">{d.note}</div>}
                  </div>
                  <KindBadge kind={d.kind} />
                  <div className="flex items-center gap-1">
                    <button onClick={() => openDoc(d.id)} title="Open" className="tick-btn-secondary text-xs !py-1.5 !px-2" data-testid={`open-doc-${d.id}`}>
                      <ExternalLink size={13} />
                    </button>
                    <button onClick={() => remove(d.id)} title="Delete" className="text-nex-muted hover:text-red-300 p-2" data-testid={`delete-doc-${d.id}`}>
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default DocumentCenterPage;
