import React, { useEffect, useRef, useState } from "react";
import axios from "axios";
import { Camera, CheckCircle2, IdCard, Upload } from "lucide-react";
import { card, ghost, h2, lpApi, lpErr, when } from "./lpApi";

const BASE = `${process.env.REACT_APP_BACKEND_URL}/api/lp/portal/resident/id-document`;

/** Resident uploads their State ID / driver's licence from their phone. A new photo replaces the old one. */
export function IdUploadCard({ token }) {
  const [doc, setDoc] = useState(undefined);
  const [img, setImg] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const cam = useRef(null);
  const pick = useRef(null);
  const load = () => lpApi(token).get("/portal/resident/id-document").then((d) => setDoc(d.document)).catch(() => setDoc(null));
  useEffect(() => { load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!doc || !doc.content_type?.startsWith("image/")) { setImg(""); return undefined; }
    let url = "";
    axios.get(`${BASE}/file`, { params: { token, v: doc.id }, responseType: "blob" }).then((r) => { url = URL.createObjectURL(r.data); setImg(url); }).catch(() => setImg(""));
    return () => url && URL.revokeObjectURL(url);
  }, [doc, token]);
  const send = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setBusy(true); setErr("");
    const fd = new FormData();
    fd.append("token", token); fd.append("file", f);
    try { const { data } = await axios.post(BASE, fd); setDoc(data.document); } catch (x) { setErr(lpErr(x)); } finally { setBusy(false); }
  };
  if (doc === undefined) return null;
  return (
    <section className={`${card} space-y-3`} data-testid="portal-id-card">
      <h2 className={h2}><IdCard className="inline h-3.5 w-3.5 mr-1 -mt-0.5" />State ID / driver's licence</h2>
      {doc ? (
        <div className="space-y-2" data-testid="portal-id-current">
          {img ? <img src={img} alt="Your ID" className="w-full max-h-56 object-contain rounded-md border border-white/10 bg-black/40" data-testid="portal-id-preview" />
            : <div className="text-sm text-white/70">{doc.file_name}</div>}
          <p className="text-xs text-white/50 flex items-center gap-1"><CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Uploaded {when(doc.uploaded_at)} · only staff who handle private records can see it</p>
        </div>
      ) : <p className="text-sm text-white/60" data-testid="portal-id-empty">Take a clear photo of the front of your State ID or driver's licence. Only staff who handle private records can see it.</p>}
      <input ref={cam} type="file" accept="image/*" capture="environment" className="hidden" onChange={send} data-testid="portal-id-camera-input" />
      <input ref={pick} type="file" accept="image/*,application/pdf" className="hidden" onChange={send} data-testid="portal-id-file-input" />
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => cam.current?.click()} data-testid="portal-id-camera" className="inline-flex items-center gap-1.5 rounded-md bg-[#d4a017] text-black font-semibold px-4 py-2.5 text-sm disabled:opacity-50"><Camera className="h-4 w-4" />{busy ? "Uploading…" : doc ? "Retake photo" : "Take photo"}</button>
        <button type="button" disabled={busy} onClick={() => pick.current?.click()} data-testid="portal-id-pick" className={ghost}><Upload className="h-3.5 w-3.5" /> Choose a file</button>
      </div>
      {doc && <p className="text-[11px] text-white/40">A new photo replaces this one.</p>}
      {err && <p className="text-sm text-red-300" data-testid="portal-id-error">{err}</p>}
    </section>
  );
}
