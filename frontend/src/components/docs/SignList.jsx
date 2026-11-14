import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2, Download, ExternalLink, FileText, Loader2, PenLine } from "lucide-react";
import { docsErr } from "@/lib/docsApi";
import { ProfileStep } from "@/components/docs/ProfileStep";
import { FilledPages } from "@/components/docs/FilledPages";
import { SignWizard } from "@/components/docs/SignWizard";

const pdfName = (t) => `${(t || "document").replace(/[^\w\- ]+/g, "").trim().replace(/\s+/g, "-") || "document"}-signed.pdf`;

function DownloadPdf({ api, base, doc, testid, compact }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const go = (e) => { e.stopPropagation(); setBusy(true); setErr(""); api.download(`${base}/${doc.id}/file`, pdfName(doc.title)).catch((x) => setErr(docsErr(x))).finally(() => setBusy(false)); };
  return (<span className="inline-flex items-center gap-2">
    <button type="button" onClick={go} disabled={busy} data-testid={testid} aria-label="Download PDF" title="Download PDF" className="inline-flex items-center gap-1.5 rounded-md border border-[#d4a017]/50 px-2.5 py-1.5 text-xs font-medium text-[#d4a017] hover:bg-[#d4a017]/10 disabled:opacity-50">
      {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}<span className={compact ? "hidden sm:inline" : ""}>Download PDF</span></button>
    {err && <span data-testid={`${testid}-error`} className="text-xs text-red-300">{err}</span>}
  </span>);
}

const btn = "inline-flex items-center justify-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium disabled:opacity-40";

function SignOne({ api, base, doc, onDone, onBack, prefix }) {
  const [url, setUrl] = useState(null);
  const [form, setForm] = useState(null);
  const [fills, setFills] = useState({});
  const [wizard, setWizard] = useState(false);
  const [err, setErr] = useState("");
  const wizardDocs = React.useMemo(() => [doc], [doc]);
  const name = "";
  useEffect(() => { let u; api.blobUrl(`${base}/${doc.id}/file`).then((x) => { u = x; setUrl(x); }).catch((e) => setErr(docsErr(e))); return () => u && URL.revokeObjectURL(u); }, [api, base, doc.id]);
  useEffect(() => { if (doc.status === "pending") api.get(`${base}/${doc.id}/form`).then(setForm).catch(() => setForm({ fields: [] })); }, [api, base, doc.id, doc.status]);
  const blanks = (form?.fields || []).filter((f) => f.editable);
  const filled = doc.status === "pending" && form?.fields?.length > 0;
  const read = doc.kind === "read";
  return (
    <div data-testid={`${prefix}-view`} className="space-y-3">
      <button type="button" onClick={onBack} data-testid={`${prefix}-back`} className="inline-flex items-center gap-1 text-sm text-white/60 hover:text-white"><ArrowLeft className="h-4 w-4" /> All documents</button>
      <div className="flex items-center gap-2"><h3 className="text-lg text-white font-medium flex-1" data-testid={`${prefix}-title`}>{doc.title}</h3>
        {doc.status === "signed" ? <DownloadPdf api={api} base={base} doc={doc} testid={`${prefix}-download`} />
          : url && <a href={url} target="_blank" rel="noreferrer" data-testid={`${prefix}-open-full`} className="text-xs text-[#d4a017] inline-flex items-center gap-1">Open full screen <ExternalLink className="h-3 w-3" /></a>}</div>
      {filled ? <>
        <p className="text-xs text-white/60" data-testid={`${prefix}-filled-note`}>Your details are already filled in.{blanks.length ? ` Fill in the ${blanks.length} yellow box${blanks.length > 1 ? "es" : ""}.` : ""} Scroll to read every page.</p>
        <div className="max-h-[60vh] overflow-y-auto rounded-md border border-white/10 bg-slate-200 p-2 sm:p-4"><FilledPages api={api} base={base} qid={doc.id} form={form} fills={fills} setFills={setFills} typedName={name} prefix={prefix} /></div>
      </> : url ? <iframe title={doc.title} src={url} data-testid={`${prefix}-pdf`} className="w-full h-[52vh] rounded-md border border-white/10 bg-white" />
        : !err && <div className="h-40 flex items-center justify-center text-white/50"><Loader2 className="h-5 w-5 animate-spin" /></div>}
      {doc.status === "signed" ? <p data-testid={`${prefix}-signed-note`} className="text-emerald-300 text-sm flex items-center gap-2"><CheckCircle2 className="h-4 w-4" /> You {read ? "acknowledged" : "signed"} this on {doc.signed_at_local}.</p> : (
        <button type="button" onClick={() => setWizard(true)} data-testid={`${prefix}-submit`} className={`${btn} w-full sm:w-auto bg-[#d4a017] text-black`}>
          <PenLine className="h-4 w-4" /> {read ? "Acknowledge" : blanks.length ? "Fill in & sign" : "Sign"}</button>)}
      {err && <p data-testid={`${prefix}-error`} className="text-sm text-red-300">{err}</p>}
      <SignWizard api={api} base={base} docs={wizardDocs} seed={fills} open={wizard} onClose={(signed) => { setWizard(false); if (signed) onDone(); }} prefix={`${prefix}-wizard`} />
    </div>
  );
}

/** Recipient list for residents, staff and partners: "You have N to sign" → read → type name → Sign → next one. */
export function SignList({ api, base, prefix = "my-docs", onCount }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(null);
  const [wizard, setWizard] = useState(false);
  const autoOpened = React.useRef(false);
  const load = useCallback(() => api.get(base).then((d) => { setData(d); onCount?.(d.waiting); }).catch((e) => setErr(docsErr(e))), [api, base, onCount]);
  useEffect(() => { load(); }, [load]);
  const waitingDocs = React.useMemo(() => (data?.documents || []).filter((x) => x.status === "pending"), [data]); // eslint-disable-line react-hooks/rules-of-hooks
  useEffect(() => { if (data?.profile_complete && waitingDocs.length && !autoOpened.current) { autoOpened.current = true; setWizard(true); } }, [data, waitingDocs]); // eslint-disable-line react-hooks/rules-of-hooks
  if (err && !data) return <p data-testid={`${prefix}-error`} className="text-sm text-red-300">{err}</p>;
  if (!data) return <div className="py-6 flex justify-center text-white/50"><Loader2 className="h-5 w-5 animate-spin" /></div>;
  const rows = [...data.documents].sort((a, b) => (b.status === "pending" && b.locks_access ? 1 : 0) - (a.status === "pending" && a.locks_access ? 1 : 0));
  const doc = rows.find((x) => x.id === open);
  if (!data.profile_complete && rows.some((x) => x.status === "pending")) return <ProfileStep api={api} path={`${base}-profile`} prefix={`${prefix}-profile`} onDone={load} />;
  const nextUp = () => { load().then(() => setOpen(null)); };
  if (doc) return <SignOne api={api} base={base} doc={doc} prefix={`${prefix}-doc`} onBack={() => setOpen(null)} onDone={nextUp} />;
  if (!rows.length) return <p data-testid={`${prefix}-empty`} className="text-sm text-white/60">No documents for you right now.</p>;
  const waiting = rows.filter((x) => x.status === "pending");
  return (<>
      <SignWizard api={api} base={base} docs={waitingDocs} open={wizard} onClose={() => { setWizard(false); load(); }} prefix={`${prefix}-wizard`} />
    <div data-testid={prefix} className="space-y-3">
      <p data-testid={`${prefix}-summary`} className={`text-sm ${waiting.length ? "text-[#d4a017]" : "text-emerald-300"}`}>
        {waiting.length ? `You have ${waiting.length} document${waiting.length > 1 ? "s" : ""} to sign. Each one takes about a minute.` : "All done. Everything is signed."}</p>
      {waiting.length > 0 && <button type="button" onClick={() => setWizard(true)} data-testid={`${prefix}-start`} className={`${btn} bg-[#d4a017] text-black`}><PenLine className="h-4 w-4" /> Start signing</button>}
      <ul className="divide-y divide-white/5 rounded-md border border-white/10">
        {rows.map((x) => (
          <li key={x.id} className="flex items-center hover:bg-white/[0.03]"><button type="button" onClick={() => setOpen(x.id)} data-testid={`${prefix}-row-${x.id}`} className="flex-1 min-w-0 text-left px-4 py-3 flex items-center gap-3">
            <FileText className="h-4 w-4 shrink-0 text-white/40" /><span className="flex-1 min-w-0 flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-3"><span className="min-w-0 truncate text-white/90">{x.title}</span>
            {x.status === "pending" && x.locks_access && <span data-testid={`${prefix}-required-${x.id}`} className="self-start sm:self-auto shrink-0 text-[10px] font-mono uppercase tracking-[0.12em] px-1.5 py-0.5 border border-red-400/50 text-red-300">Required to continue</span>}</span>
          </button>{x.status === "signed" && <span className="shrink-0 pr-2"><DownloadPdf api={api} base={base} doc={x} compact testid={`${prefix}-download-${x.id}`} /></span>}
            <span className={`shrink-0 pr-4 text-xs ${x.status === "pending" ? "text-[#d4a017]" : "text-emerald-300"}`}>{x.status === "pending" ? (x.kind === "read" ? "To read" : "To sign") : x.status === "excused" ? "Excused" : "Done"}</span></li>
        ))}
      </ul>
    </div>
  </>);
}
