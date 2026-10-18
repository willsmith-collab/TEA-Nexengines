import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2, ExternalLink, FileText, Loader2, PenLine } from "lucide-react";
import { docsErr } from "@/lib/docsApi";
import { ProfileStep } from "@/components/docs/ProfileStep";
import { FilledPages } from "@/components/docs/FilledPages";

const btn = "inline-flex items-center justify-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium disabled:opacity-40";

function SignOne({ api, base, doc, onDone, onBack, prefix }) {
  const [url, setUrl] = useState(null);
  const [form, setForm] = useState(null);
  const [fills, setFills] = useState({});
  const [name, setName] = useState("");
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { let u; api.blobUrl(`${base}/${doc.id}/file`).then((x) => { u = x; setUrl(x); }).catch((e) => setErr(docsErr(e))); return () => u && URL.revokeObjectURL(u); }, [api, base, doc.id]);
  useEffect(() => { if (doc.status === "pending") api.get(`${base}/${doc.id}/form`).then(setForm).catch(() => setForm({ fields: [] })); }, [api, base, doc.id, doc.status]);
  const blanks = (form?.fields || []).filter((f) => f.editable);
  const missing = blanks.filter((f) => f.required && !String(fills[f.id] || "").trim());
  const sign = async () => {
    setBusy(true); setErr("");
    try { await api.post(`${base}/${doc.id}/sign`, { typed_name: name, agree, fills }); onDone(); } catch (e) { setErr(docsErr(e)); } finally { setBusy(false); }
  };
  const filled = doc.status === "pending" && form?.fields?.length > 0;
  const read = doc.kind === "read";
  return (
    <div data-testid={`${prefix}-view`} className="space-y-3">
      <button type="button" onClick={onBack} data-testid={`${prefix}-back`} className="inline-flex items-center gap-1 text-sm text-white/60 hover:text-white"><ArrowLeft className="h-4 w-4" /> All documents</button>
      <div className="flex items-center gap-2"><h3 className="text-lg text-white font-medium flex-1" data-testid={`${prefix}-title`}>{doc.title}</h3>
        {url && <a href={url} target="_blank" rel="noreferrer" data-testid={`${prefix}-open-full`} className="text-xs text-[#d4a017] inline-flex items-center gap-1">Open full screen <ExternalLink className="h-3 w-3" /></a>}</div>
      {filled ? <>
        <p className="text-xs text-white/60" data-testid={`${prefix}-filled-note`}>Your details are already filled in.{blanks.length ? ` Fill in the ${blanks.length} yellow box${blanks.length > 1 ? "es" : ""}.` : ""} Scroll to read every page.</p>
        <div className="max-h-[60vh] overflow-y-auto rounded-md border border-white/10 bg-slate-200 p-2 sm:p-4"><FilledPages api={api} base={base} qid={doc.id} form={form} fills={fills} setFills={setFills} typedName={name} prefix={prefix} /></div>
      </> : url ? <iframe title={doc.title} src={url} data-testid={`${prefix}-pdf`} className="w-full h-[52vh] rounded-md border border-white/10 bg-white" />
        : !err && <div className="h-40 flex items-center justify-center text-white/50"><Loader2 className="h-5 w-5 animate-spin" /></div>}
      {doc.status === "signed" ? <p data-testid={`${prefix}-signed-note`} className="text-emerald-300 text-sm flex items-center gap-2"><CheckCircle2 className="h-4 w-4" /> You {read ? "acknowledged" : "signed"} this on {doc.signed_at_local}.</p> : (
        <div className="space-y-3 rounded-md border border-white/10 bg-white/[0.03] p-4">
          <label className="block space-y-1"><span className="text-sm text-white/70">Type your full name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} data-testid={`${prefix}-name`} autoComplete="name" className="w-full rounded-md bg-black/40 border border-white/15 px-3 py-2.5 text-white outline-none focus:border-[#d4a017]" /></label>
          {name.trim().length > 1 && <div data-testid={`${prefix}-preview`} className="text-3xl text-white/90" style={{ fontFamily: "'Great Vibes', cursive" }}>{name}</div>}
          <label className="flex items-start gap-2 text-sm text-white/80"><input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} data-testid={`${prefix}-agree`} className="mt-1" />
            {read ? "I have read and understand this document. My typed name is my acknowledgement." : "I have read this document and agree to it. My typed name is my legal signature."}</label>
          {missing.length > 0 && <p data-testid={`${prefix}-missing`} className="text-xs text-amber-200">Still to fill in: {missing.map((f) => f.label).join(", ")}</p>}
          {err && <p data-testid={`${prefix}-error`} className="text-sm text-red-300">{err}</p>}
          <button type="button" disabled={busy || !agree || name.trim().length < 2 || missing.length > 0} onClick={sign} data-testid={`${prefix}-submit`} className={`${btn} w-full sm:w-auto bg-[#d4a017] text-black`}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <PenLine className="h-4 w-4" />} {read ? "I've read it" : "Sign"}</button>
        </div>)}
    </div>
  );
}

/** Recipient list for residents, staff and partners: "You have N to sign" → read → type name → Sign → next one. */
export function SignList({ api, base, prefix = "my-docs", onCount }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(null);
  const load = useCallback(() => api.get(base).then((d) => { setData(d); onCount?.(d.waiting); }).catch((e) => setErr(docsErr(e))), [api, base, onCount]);
  useEffect(() => { load(); }, [load]);
  if (err && !data) return <p data-testid={`${prefix}-error`} className="text-sm text-red-300">{err}</p>;
  if (!data) return <div className="py-6 flex justify-center text-white/50"><Loader2 className="h-5 w-5 animate-spin" /></div>;
  const rows = data.documents;
  const doc = rows.find((x) => x.id === open);
  if (!data.profile_complete && rows.some((x) => x.status === "pending")) return <ProfileStep api={api} path={`${base}-profile`} prefix={`${prefix}-profile`} onDone={load} />;
  const nextUp = () => { load().then(() => setOpen(null)); };
  if (doc) return <SignOne api={api} base={base} doc={doc} prefix={`${prefix}-doc`} onBack={() => setOpen(null)} onDone={nextUp} />;
  if (!rows.length) return <p data-testid={`${prefix}-empty`} className="text-sm text-white/60">No documents for you right now.</p>;
  const waiting = rows.filter((x) => x.status === "pending");
  return (
    <div data-testid={prefix} className="space-y-3">
      <p data-testid={`${prefix}-summary`} className={`text-sm ${waiting.length ? "text-[#d4a017]" : "text-emerald-300"}`}>
        {waiting.length ? `You have ${waiting.length} document${waiting.length > 1 ? "s" : ""} to sign. Each one takes about a minute.` : "All done. Everything is signed."}</p>
      {waiting.length > 0 && <button type="button" onClick={() => setOpen(waiting[0].id)} data-testid={`${prefix}-start`} className={`${btn} bg-[#d4a017] text-black`}><PenLine className="h-4 w-4" /> Start signing</button>}
      <ul className="divide-y divide-white/5 rounded-md border border-white/10">
        {rows.map((x) => (
          <li key={x.id}><button type="button" onClick={() => setOpen(x.id)} data-testid={`${prefix}-row-${x.id}`} className="w-full text-left px-4 py-3 flex items-center gap-3 hover:bg-white/[0.03]">
            <FileText className="h-4 w-4 text-white/40" /><span className="flex-1 min-w-0 truncate text-white/90">{x.title}</span>
            <span className={`text-xs ${x.status === "pending" ? "text-[#d4a017]" : "text-emerald-300"}`}>{x.status === "pending" ? (x.kind === "read" ? "To read" : "To sign") : x.status === "excused" ? "Excused" : "Done"}</span>
          </button></li>
        ))}
      </ul>
    </div>
  );
}
