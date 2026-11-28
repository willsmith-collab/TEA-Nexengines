import React, { useRef, useState } from "react";
import { FileUp, Loader2, Mic, Square } from "lucide-react";
import { toast } from "sonner";
import { schApi, schErr } from "@/lib/schApi";

/** Step 1: drop a PDF transcript or dictate; the text can be checked/edited before the AI reads it. */
export default function DispatchInput({ onStart }) {
  const [text, setText] = useState("");
  const [source, setSource] = useState({ kind: "typed", name: "" });
  const [busy, setBusy] = useState("");
  const [over, setOver] = useState(false);
  const [rec, setRec] = useState(null);
  const chunks = useRef([]);
  const fileRef = useRef(null);

  const readPdf = async (f) => {
    if (!f) return;
    if (f.type !== "application/pdf" && !f.name.toLowerCase().endsWith(".pdf")) { toast.error("Drop a PDF file"); return; }
    setBusy("pdf");
    try { const fd = new FormData(); fd.append("file", f); const d = await schApi.upload("/dispatch/pdf", fd); setText(d.text); setSource({ kind: "pdf", name: f.name }); toast.success(`Read ${d.pages} page${d.pages === 1 ? "" : "s"}`); }
    catch (e) { toast.error(schErr(e)); } finally { setBusy(""); }
  };
  const start = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      chunks.current = [];
      mr.ondataavailable = (e) => e.data.size && chunks.current.push(e.data);
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setBusy("voice");
        try { const fd = new FormData(); fd.append("file", new Blob(chunks.current, { type: "audio/webm" }), "dictation.webm"); const d = await schApi.upload("/dispatch/transcribe", fd);
          setText((t) => (t ? `${t}\n${d.text}` : d.text)); setSource((s) => ({ kind: s.kind === "pdf" ? "pdf" : "voice", name: s.name })); }
        catch (e) { toast.error(schErr(e)); } finally { setBusy(""); }
      };
      mr.start(); setRec(mr);
    } catch { toast.error("Microphone access was blocked. Allow it in the browser and try again."); }
  };
  const stop = () => { rec?.stop(); setRec(null); };
  const analyze = async () => {
    setBusy("ai");
    try { onStart(await schApi.post("/dispatch/sessions", { text, source: source.kind, file_name: source.name })); }
    catch (e) { toast.error(schErr(e)); } finally { setBusy(""); }
  };
  return (
    <div className="space-y-4" data-testid="dispatch-input">
      <div className="grid md:grid-cols-2 gap-4">
        <button type="button" data-testid="dispatch-drop-zone" onClick={() => fileRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); readPdf(e.dataTransfer.files?.[0]); }}
          className={`h-40 border-2 border-dashed rounded-sm flex flex-col items-center justify-center gap-2 transition-colors ${over ? "border-nex-gold bg-nex-gold/10" : "border-white/15 hover:border-nex-gold/60"}`}>
          {busy === "pdf" ? <Loader2 className="h-6 w-6 animate-spin text-nex-gold" /> : <FileUp className="h-6 w-6 text-nex-gold" />}
          <span className="text-sm text-white">Drop a PDF transcript here</span><span className="text-[11px] text-nex-muted">or click to choose a file</span>
        </button>
        <input ref={fileRef} type="file" accept="application/pdf,.pdf" hidden data-testid="dispatch-file-input" onChange={(e) => { readPdf(e.target.files?.[0]); e.target.value = ""; }} />
        <button type="button" data-testid="dispatch-mic-button" onClick={rec ? stop : start} disabled={busy === "voice"}
          className={`h-40 border rounded-sm flex flex-col items-center justify-center gap-2 transition-colors ${rec ? "border-red-400 bg-red-500/10" : "border-white/15 hover:border-nex-gold/60"}`}>
          {busy === "voice" ? <Loader2 className="h-6 w-6 animate-spin text-nex-gold" /> : rec ? <Square className="h-6 w-6 text-red-300 animate-pulse" /> : <Mic className="h-6 w-6 text-nex-gold" />}
          <span className="text-sm text-white">{busy === "voice" ? "Turning speech into text…" : rec ? "Recording · tap to stop" : "Tap to dictate"}</span>
          <span className="text-[11px] text-nex-muted">Voice-to-text by OpenAI Whisper</span>
        </button>
      </div>
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={9} placeholder="The transcript shows here. You can also type or paste it."
        data-testid="dispatch-text" className="w-full bg-black/40 border border-white/15 rounded-sm p-3 text-sm text-nex-silver focus:outline-none focus:border-nex-gold/60" />
      <div className="flex items-center gap-3">
        <span className="font-mono text-[10px] text-nex-muted mr-auto">{source.name ? `From ${source.name} · ` : ""}{text.length.toLocaleString()} characters</span>
        <button type="button" onClick={analyze} disabled={text.trim().length < 20 || !!busy || !!rec} data-testid="dispatch-analyze"
          className="px-4 py-2 bg-nex-gold text-black text-sm font-semibold rounded-sm disabled:opacity-40 inline-flex items-center gap-2">
          {busy === "ai" && <Loader2 className="h-4 w-4 animate-spin" />} Analyze
        </button>
      </div>
    </div>
  );
}
