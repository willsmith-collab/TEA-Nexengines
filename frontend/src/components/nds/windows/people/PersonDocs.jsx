import React, { useState } from "react";
import { toast } from "sonner";
import { Download, Eye, Send } from "lucide-react";
import { docsApi, docsErr } from "@/lib/docsApi";
import { peopleApi } from "@/lib/peopleApi";
import { Empty, ErrorBox, field, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { GhostButton, GoldButton, labelCls, Pill } from "@/components/nds/windows/resident/ui";

const TONE = { pending: "yellow", signed: "green", excused: "blue", voided: "dim", replaced: "dim" };
const WORD = { pending: "waiting", signed: "signed", excused: "excused", voided: "cancelled", replaced: "replaced" };

/** Their signed copies (view / download), what's waiting (remind), and sending them a document. */
export default function PersonDocs({ kind, pid, data, onChanged }) {
  const [state, load] = useLoad(() => peopleApi.get(`/${kind}/${pid}/documents`), [kind, pid]);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); load(); onChanged(); } catch (e) { toast.error(docsErr(e)); } finally { setBusy(false); } };
  if (state.loading && !state.data) return <Loading testid="person-docs-loading" />;
  if (state.error) return <ErrorBox testid="person-docs-error" error={state.error} onRetry={load} />;
  const { documents, library } = state.data;
  const groups = [["Waiting to sign", documents.filter((x) => x.status === "pending")], ["Signed", documents.filter((x) => x.status === "signed")],
    ["Other", documents.filter((x) => !["pending", "signed"].includes(x.status))]];
  const file = (x) => `${x.title} - ${data.person.name} (signed).pdf`;
  return (
    <div className="space-y-6" data-testid="person-docs">
      <div className="flex flex-wrap gap-2 items-end">
        <label className="flex-1 min-w-[220px]"><span className={labelCls}>Send them a document</span>
          <select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="person-docs-send-select" className={`${field} w-full`}>
            <option value="">Pick a document…</option>{library.map((l) => <option key={l.id} value={l.id}>{l.title}</option>)}</select></label>
        <GoldButton disabled={busy || !pick} onClick={() => run(() => docsApi.post("/requests", { library_id: pick, person_id: pid }).then(() => setPick("")), "Sent. It's in their To sign list.")} data-testid="person-docs-send">
          <Send className="h-3 w-3" /> Send</GoldButton>
      </div>
      {!documents.length ? <Empty testid="person-docs-empty">No documents yet.</Empty> : groups.filter(([, rows]) => rows.length).map(([title, rows]) => (
        <section key={title} className="space-y-2">
          <div className={labelCls}>{title} · {rows.length}</div>
          <ul className="divide-y divide-white/5 border border-white/10 rounded-sm">{rows.map((x) => (
            <li key={x.id} data-testid={`person-doc-${x.id}`} className="px-4 py-2.5 flex flex-wrap items-center gap-3">
              <div className="flex-1 min-w-[200px]"><div className="text-nex-silver">{x.title} <span className="text-xs text-nex-muted">v{x.version}</span></div>
                <div className="text-xs text-nex-muted">{x.status === "signed" ? `Signed ${x.signed_at_local || (x.signed_at || "").slice(0, 10)}` : `Sent ${(x.sent_at || "").slice(0, 10)}`}{x.void_reason ? ` · ${x.void_reason}` : ""}</div></div>
              <Pill tone={TONE[x.status] || "dim"}>{WORD[x.status] || x.status}</Pill>
              {x.status === "signed" && <>
                <GhostButton onClick={() => docsApi.openPdf(`/requests/${x.id}/signed-pdf`).catch((e) => toast.error(docsErr(e)))} data-testid={`person-doc-view-${x.id}`}><Eye className="h-3 w-3" /> View</GhostButton>
                <GhostButton onClick={() => docsApi.download(`/requests/${x.id}/signed-pdf`, file(x)).catch((e) => toast.error(docsErr(e)))} data-testid={`person-doc-download-${x.id}`}><Download className="h-3 w-3" /> Download</GhostButton></>}
              {x.status === "pending" && <GhostButton disabled={busy} onClick={() => run(() => docsApi.post(`/requests/${x.id}/remind`), "Reminder sent")} data-testid={`person-doc-remind-${x.id}`}>Remind</GhostButton>}
            </li>))}</ul>
        </section>))}
    </div>
  );
}
