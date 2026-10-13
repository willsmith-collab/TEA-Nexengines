import React, { useState } from "react";
import { Archive, Download, RotateCw } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { ASG_CHIP, DOC_CHIP, RECIPIENT_TYPES, docApi, docErr, docPref, isSa } from "@/lib/docApi";
import { Empty, ErrorBox, Loading, btnGold, field, useLoad, when } from "@/components/nds/windows/finance/parts";
import { StatusChip } from "@/components/nds/windows/doc/parts";
import { VoidBox } from "@/components/nds/windows/doc/DocumentDetail";

const KEYS = ["q", "document_type", "status", "recipient_type", "date_from", "date_to"];
const loadFilters = () => { try { return JSON.parse(docPref.get("vault_filters", "{}")); } catch { return {}; } };

export default function DocVaultContent() {
  const { user } = useAuth();
  const [f, setFState] = useState(loadFilters);
  const setF = (k, v) => setFState((x) => { const n = { ...x, [k]: v }; docPref.set("vault_filters", JSON.stringify(n)); return n; });
  const params = Object.fromEntries(KEYS.filter((k) => f[k]).map((k) => [k, f[k]]));
  const key = JSON.stringify(params);
  const [state, load] = useLoad(() => Promise.all([docApi.get("/vault", params), docApi.get("/config")]).then(([v, c]) => ({ ...v, config: c })), [key]);
  const download = (r) => docApi.openPdf("/vault/download", { document_id: r.document_id, ...(r.signature_id ? { signature_id: r.signature_id } : {}) }).catch((e) => toast.error(docErr(e)));
  return (
    <div data-testid="doc-vault" className="flex flex-col h-full">
      <div className="px-5 py-3 border-b border-white/10 flex flex-wrap items-center gap-2">
        <Archive className="h-4 w-4 text-nex-gold" />
        <span data-testid="doc-vault-label" className="font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold mr-2">Document Vault · read-only</span>
        <input data-testid="doc-vault-search" className={`${field} flex-1 min-w-[140px]`} placeholder="Search title or recipient…" value={f.q || ""} onChange={(e) => setF("q", e.target.value)} />
        <select data-testid="doc-vault-type" className={field} value={f.document_type || ""} onChange={(e) => setF("document_type", e.target.value)}>
          <option value="">All types</option>{(state.data?.config.document_types || []).map((t) => <option key={t}>{t}</option>)}
        </select>
        <select data-testid="doc-vault-status" className={field} value={f.status || ""} onChange={(e) => setF("status", e.target.value)}>
          <option value="">Any status</option>{["finalized", "assigned", "signed", "voided"].map((s) => <option key={s} value={s}>{DOC_CHIP[s][1]}</option>)}
        </select>
        <select data-testid="doc-vault-recipient" className={field} value={f.recipient_type || ""} onChange={(e) => setF("recipient_type", e.target.value)}>
          <option value="">Assigned to: anyone</option>{RECIPIENT_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <input type="date" data-testid="doc-vault-from" className={field} value={f.date_from || ""} onChange={(e) => setF("date_from", e.target.value)} />
        <input type="date" data-testid="doc-vault-to" className={field} value={f.date_to || ""} onChange={(e) => setF("date_to", e.target.value)} />
        <button type="button" onClick={load} data-testid="doc-vault-refresh" aria-label="Refresh" className="p-1.5 text-nex-muted hover:text-nex-gold"><RotateCw className="h-3.5 w-3.5" /></button>
      </div>
      {state.loading && !state.data ? <Loading testid="doc-vault-loading" />
        : state.error ? <ErrorBox testid="doc-vault-error" error={state.error} onRetry={load} /> : (
        <ul data-testid="doc-vault-list" className="flex-1 overflow-y-auto divide-y divide-white/5">
          {state.data.rows.map((r) => (
            <li key={`${r.document_id}-${r.assignment_id || "none"}`} data-testid={`doc-vault-row-${r.document_id}-${r.assignment_id || "none"}`} className="px-5 py-3 flex flex-wrap items-center gap-3">
              <div className="flex-1 min-w-[200px]">
                <div className="text-nex-silver font-medium">{r.title}</div>
                <div className="text-xs text-nex-muted">{r.document_type} · {r.recipient_name ? `${r.recipient_name} (${r.recipient_type})` : "not assigned"} · assigned {when(r.assigned_at)}{r.signed_at ? ` · signed ${when(r.signed_at)}` : ""}</div>
              </div>
              <StatusChip map={DOC_CHIP} status={r.document_status} />
              {r.assignment_status && <StatusChip map={ASG_CHIP} status={r.assignment_status} />}
              {r.document_status !== "voided" && <button type="button" onClick={() => download(r)} data-testid={`doc-vault-download-${r.document_id}-${r.assignment_id || "none"}`} className={`${btnGold} inline-flex items-center gap-1`}><Download className="h-3 w-3" /> {r.signature_id ? "Signed PDF" : "PDF"}</button>}
              {isSa(user) && r.document_status !== "voided" && <VoidBox docId={r.document_id} onDone={load} prefix={`doc-vault-${r.document_id}-${r.assignment_id || "none"}`} />}
            </li>
          ))}
          {!state.data.rows.length && <li><Empty testid="doc-vault-empty">No documents match these filters.</Empty></li>}
        </ul>
      )}
    </div>
  );
}
