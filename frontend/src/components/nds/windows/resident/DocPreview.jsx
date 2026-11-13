import React, { useEffect, useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { reApi, errMsg, saveBlob } from "@/lib/residentApi";

/** Opens a resident's uploaded file right on the board: PDFs and photos preview inline, anything else offers a download. */
export function DocPreview({ doc, onClose }) {
  const [st, setSt] = useState({ url: null, type: "", blob: null, error: null });
  useEffect(() => {
    if (!doc) return undefined;
    let url = null;
    setSt({ url: null, type: "", blob: null, error: null });
    reApi.fileBlob(doc.id).then((b) => { url = URL.createObjectURL(b); setSt({ url, type: b.type || doc.content_type || "", blob: b, error: null }); })
      .catch((e) => setSt({ url: null, type: "", blob: null, error: errMsg(e) }));
    return () => url && URL.revokeObjectURL(url);
  }, [doc]);
  const name = doc ? doc.label || doc.file_name || "Document" : "";
  const t = st.type;
  const body = st.error ? <p data-testid="doc-preview-error" className="text-sm text-red-300 p-6">{st.error}</p>
    : !st.url ? <div className="p-10 flex items-center justify-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" />Opening…</div>
    : t.startsWith("image/") ? <img data-testid="doc-preview-image" src={st.url} alt={name} className="max-h-[75vh] mx-auto object-contain" />
    : t === "application/pdf" || t.startsWith("text/") ? <iframe data-testid="doc-preview-frame" src={st.url} title={name} className="w-full h-[75vh] bg-white rounded-sm" />
    : <p data-testid="doc-preview-unsupported" className="text-sm text-nex-muted p-6">This file type can't be previewed here — use Download to open it.</p>;
  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="doc-preview" className="max-w-5xl w-[95vw] bg-[#0b1220] border-white/10">
        <DialogHeader className="flex flex-row items-center gap-3 pr-8">
          <DialogTitle className="text-nex-silver truncate flex-1">{name}</DialogTitle>
          {st.url && <a href={st.url} target="_blank" rel="noreferrer" data-testid="doc-preview-newtab" className="font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 border border-white/20 text-nex-silver hover:border-nex-gold/50">Open in new tab</a>}
          {st.blob && <button type="button" onClick={() => saveBlob(st.blob, doc.file_name || name)} data-testid="doc-preview-download"
            className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.15em] uppercase px-2 py-1 border border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10"><Download className="h-3 w-3" />Download</button>}
        </DialogHeader>
        {body}
      </DialogContent>
    </Dialog>
  );
}
