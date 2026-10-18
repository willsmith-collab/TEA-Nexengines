import React, { useState } from "react";
import { BellRing, Eye, Loader2, ShieldCheck, X } from "lucide-react";
import { toast } from "sonner";
import { OpenResidentButton } from "@/components/nds/OpenResidentButton";
import { AUD_LABEL, docsApi, docsErr } from "@/lib/docsApi";
import { btnGold, Empty, ErrorBox, Loading, useLoad, when } from "@/components/nds/windows/finance/parts";

const MARK = { signed: ["✓", "text-emerald-300"], excused: ["E", "text-sky-300"], pending: ["⏳", "text-amber-300"], outdated: ["↻", "text-orange-300"] };
const openSigned = (id) => docsApi.openPdf(`/requests/${id}/signed-pdf`).catch((e) => toast.error(docsErr(e)));

function CellMenu({ cell, doc, person, canExcuse, onClose, reload }) {
  const [busy, setBusy] = useState(false);
  const run = async (fn, msg) => { setBusy(true); try { const d = await fn(); toast.success(typeof msg === "function" ? msg(d) : msg); reload(); onClose(); } catch (e) { toast.error(docsErr(e)); } finally { setBusy(false); } };
  const excuse = () => { const reason = window.prompt(`Why is ${person.name} excused from "${doc.title}"?`); if (reason) run(() => docsApi.post(`/requests/${cell.id}/excuse`, { reason }), "Excused"); };
  return (
    <div data-testid="docs-cell-menu" className="absolute z-20 mt-1 left-0 w-64 p-3 rounded-sm border border-white/15 bg-[#0d1220] shadow-xl space-y-2 text-left">
      <div className="flex items-start gap-2"><div className="flex-1 text-xs text-nex-silver">{doc.title}<br /><span className="text-nex-muted">{person.name}</span></div>
        <button type="button" onClick={onClose} aria-label="Close" data-testid="docs-cell-close"><X className="h-3.5 w-3.5 text-nex-muted" /></button></div>
      {!cell && <p className="text-xs text-nex-muted">Not sent (optional document).</p>}
      {!cell && <button type="button" disabled={busy} onClick={() => run(() => docsApi.post("/requests", { library_id: doc.id, person_id: person.id }), "Sent")} data-testid="docs-cell-send" className={btnGold}>Send to them</button>}
      {cell?.status === "signed" && <><p className="text-xs text-emerald-300">Signed {when(cell.signed_at)}</p>
        <button type="button" onClick={() => openSigned(cell.id)} data-testid="docs-cell-view-signed" className={`${btnGold} inline-flex items-center gap-1`}><Eye className="h-3 w-3" /> View signed copy</button></>}
      {cell?.status === "excused" && <p className="text-xs text-sky-300">Excused by {cell.excuse?.by?.name}: {cell.excuse?.reason}</p>}
      {cell?.status === "pending" && <><p className="text-xs text-amber-200">Waiting since {when(cell.sent_at)}{cell.reminded ? ` · reminded ${cell.reminded}×` : ""}</p>
        <button type="button" disabled={busy} onClick={() => run(() => docsApi.post(`/requests/${cell.id}/remind`), (d) => (d.emailed ? "Reminder emailed" : "Reminder logged. They'll see it when they sign in."))} data-testid="docs-cell-remind" className={`${btnGold} inline-flex items-center gap-1`}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <BellRing className="h-3 w-3" />} Remind</button>
        {canExcuse && <button type="button" disabled={busy} onClick={excuse} data-testid="docs-cell-excuse" className={`${btnGold} inline-flex items-center gap-1 ml-2`}><ShieldCheck className="h-3 w-3" /> Excuse</button>}</>}
      {cell?.status === "outdated" && <p className="text-xs text-orange-200">Signed an older version. A new one is waiting.</p>}
    </div>
  );
}

export function GridTab() {
  const [aud, setAud] = useState("resident");
  const [menu, setMenu] = useState(null);
  const [onlyMissing, setOnlyMissing] = useState(true);
  const [state, load] = useLoad(() => docsApi.get("/grid", { audience: aud }), [aud]);
  const tabs = <div className="flex gap-2" data-testid="docs-grid-audience">{Object.entries(AUD_LABEL).map(([k, v]) => <button key={k} type="button" onClick={() => { setAud(k); setMenu(null); }} aria-pressed={aud === k} data-testid={`docs-grid-aud-${k}`}
    className={`px-3 py-1 rounded-full border font-mono text-[10px] tracking-[0.16em] uppercase ${aud === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{v}</button>)}</div>;
  if (state.loading && !state.data) return <div className="space-y-4">{tabs}<Loading testid="docs-grid-loading" /></div>;
  if (state.error) return <div className="space-y-4">{tabs}<ErrorBox testid="docs-grid-error" error={state.error} onRetry={load} /></div>;
  const { documents: docs, people, can_excuse: canExcuse } = state.data;
  const shown = onlyMissing ? people.filter((p) => p.missing) : people;
  const missingTotal = people.filter((p) => p.missing).length;
  return (
    <div className="space-y-4" data-testid="docs-grid">
      {tabs}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span data-testid="docs-grid-summary" className={missingTotal ? "text-amber-200" : "text-emerald-300"}>{missingTotal ? `${missingTotal} of ${people.length} still have documents waiting` : `Everyone is up to date (${people.length})`}</span>
        <label className="ml-auto flex items-center gap-1.5 text-xs text-nex-muted"><input type="checkbox" checked={onlyMissing} onChange={(e) => setOnlyMissing(e.target.checked)} data-testid="docs-grid-only-missing" /> Only show people missing something</label>
      </div>
      {!docs.length ? <Empty testid="docs-grid-empty">No documents for {AUD_LABEL[aud].toLowerCase()} yet. Add them in the Library tab.</Empty> : (
        <div className="overflow-x-auto border border-white/10 rounded-sm">
          <table className="text-sm min-w-full" data-testid="docs-grid-table">
            <thead><tr className="text-left text-xs text-nex-muted"><th className="px-3 py-2 sticky left-0 bg-[#0b0f1a]">Person</th>
              {docs.map((d) => <th key={d.id} className="px-3 py-2 max-w-[140px] font-normal" title={d.title}><span className="line-clamp-2">{d.title}</span>{!d.required && <span className="block text-[10px]">optional</span>}</th>)}</tr></thead>
            <tbody className="divide-y divide-white/5">
              {shown.map((p) => <tr key={p.id} data-testid={`docs-grid-row-${p.id}`}>
                <td className="px-3 py-2 text-nex-silver whitespace-nowrap sticky left-0 bg-[#0b0f1a]">{p.name}{aud === "resident" && <OpenResidentButton residentId={p.id} name={p.name} className="ml-2" />}{p.missing > 0 && <span className="ml-2 text-xs text-amber-300">{p.missing} waiting</span>}</td>
                {docs.map((d) => { const c = p.cells[d.id]; const [m, tone] = c ? MARK[c.status] || ["?", ""] : ["–", "text-nex-muted"]; const k = `${p.id}:${d.id}`;
                  return <td key={d.id} className="px-3 py-2 relative"><button type="button" onClick={() => setMenu(menu === k ? null : k)} data-testid={`docs-cell-${p.id}-${d.id}`} className={`w-8 h-8 rounded-sm hover:bg-white/5 ${tone}`}>{m}</button>
                    {menu === k && <CellMenu cell={c} doc={d} person={p} canExcuse={canExcuse} onClose={() => setMenu(null)} reload={load} />}</td>; })}
              </tr>)}
            </tbody>
          </table>
          {!shown.length && <Empty testid="docs-grid-none">Nobody is missing anything.</Empty>}
        </div>)}
      <p className="text-xs text-nex-muted">✓ signed · ⏳ waiting · E excused · ↻ new version waiting · – not sent. Tap any box for options.</p>
    </div>
  );
}
