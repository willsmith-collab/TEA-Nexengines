import React, { useState } from "react";
import { BellRing, ChevronDown, Eye, FileText, Loader2, ShieldCheck, X } from "lucide-react";
import { toast } from "sonner";
import { OpenResidentButton } from "@/components/nds/OpenResidentButton";
import { AUD_LABEL, docsApi, docsErr } from "@/lib/docsApi";
import { btnGold, Empty, ErrorBox, Loading, useLoad, when } from "@/components/nds/windows/finance/parts";

const MARK = { signed: ["✓", "text-emerald-300"], excused: ["E", "text-sky-300"], pending: ["⏳", "text-amber-300"], outdated: ["↻", "text-orange-300"] };
const openSigned = (id) => docsApi.openPdf(`/requests/${id}/signed-pdf`).catch((e) => toast.error(docsErr(e)));

function CellMenu({ cell, doc, person, canExcuse, onClose, reload, inline }) {
  const [busy, setBusy] = useState(false);
  const run = async (fn, msg) => { setBusy(true); try { const d = await fn(); toast.success(typeof msg === "function" ? msg(d) : msg); reload(); onClose(); } catch (e) { toast.error(docsErr(e)); } finally { setBusy(false); } };
  const excuse = () => { const reason = window.prompt(`Why is ${person.name} excused from "${doc.title}"?`); if (reason) run(() => docsApi.post(`/requests/${cell.id}/excuse`, { reason }), "Excused"); };
  return (
    <div data-testid="docs-cell-menu" className={`${inline ? "mt-2 w-full" : "absolute z-20 mt-1 left-0 w-64 shadow-xl"} p-3 rounded-sm border border-white/15 bg-[#0d1220] space-y-2 text-left`}>
      <div className="flex items-start gap-2"><div className="flex-1 text-xs text-nex-silver">{doc.title}<br /><span className="text-nex-muted">{person.name}</span></div>
        <button type="button" onClick={onClose} aria-label="Close" data-testid="docs-cell-close"><X className="h-3.5 w-3.5 text-nex-muted" /></button></div>
      {!cell && <p className="text-xs text-nex-muted">Not sent yet{doc.required ? "" : " (optional document)"}.</p>}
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
  const waitingFor = (d) => people.filter((p) => { const c = p.cells[d.id]; return c ? ["pending", "outdated"].includes(c.status) : d.required; });
  const rows = docs.map((d) => ({ d, waiting: waitingFor(d), signed: people.filter((p) => ["signed", "excused"].includes(p.cells[d.id]?.status)).length }));
  const shown = onlyMissing ? rows.filter((r) => r.waiting.length) : rows;
  const missingTotal = people.filter((p) => p.missing).length;
  return (
    <div className="space-y-4" data-testid="docs-grid">
      {tabs}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span data-testid="docs-grid-summary" className={missingTotal ? "text-amber-200" : "text-emerald-300"}>{missingTotal ? `${missingTotal} of ${people.length} still have documents waiting` : `Everyone is up to date (${people.length})`}</span>
        <label className="ml-auto flex items-center gap-1.5 text-xs text-nex-muted"><input type="checkbox" checked={onlyMissing} onChange={(e) => setOnlyMissing(e.target.checked)} data-testid="docs-grid-only-missing" /> Only show documents someone still needs</label>
      </div>
      {!docs.length ? <Empty testid="docs-grid-empty">No documents for {AUD_LABEL[aud].toLowerCase()} yet. Add them in the Library tab.</Empty> : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 items-start" data-testid="docs-grid-cards">
          {shown.map((r) => <DocCard key={r.d.id} {...r} people={people} aud={aud} canExcuse={canExcuse} menu={menu} setMenu={setMenu} reload={load} />)}
          {!shown.length && <Empty testid="docs-grid-none">Nobody is missing anything.</Empty>}
        </div>)}
      <p className="text-xs text-nex-muted">Tap a document to see who still needs it, then tap a name to remind, excuse or send.</p>
    </div>
  );
}

const STATUS_TEXT = { pending: "Waiting to sign", outdated: "New version waiting", signed: "Signed", excused: "Excused" };

/** One card per document: signed progress, and (tap) the people who still need it. */
function DocCard({ d, waiting, signed, people, aud, canExcuse, menu, setMenu, reload }) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const total = people.length || 1;
  const list = all ? people : waiting;
  return (
    <div data-testid={`docs-doc-card-${d.id}`} className="relative overflow-hidden border border-white/[0.08] bg-[rgba(17,26,46,0.75)] rounded-sm">
      <span className={`absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r ${waiting.length ? "from-amber-500 to-yellow-300" : "from-emerald-500 to-emerald-300"}`} />
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} data-testid={`docs-doc-toggle-${d.id}`} className="w-full text-left p-4 pt-5 space-y-2">
        <div className="flex items-start gap-3">
          <div className={`w-8 h-8 shrink-0 grid place-items-center rounded-lg border border-slate-800 bg-navy-950 ${waiting.length ? "text-amber-300" : "text-emerald-300"}`}><FileText className="w-3.5 h-3.5" /></div>
          <div className="flex-1 min-w-0">
            <div className="font-serif text-[0.95rem] font-bold text-slate-100 leading-tight break-words">{d.title}</div>
            <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-slate-500">{d.required ? "required" : "optional"}</div>
          </div>
          <ChevronDown className={`h-4 w-4 text-slate-500 shrink-0 transition-transform ${open ? "rotate-180" : ""}`} />
        </div>
        <div className="flex items-baseline gap-2">
          <span data-testid={`docs-doc-waiting-${d.id}`} className={`text-2xl font-serif ${waiting.length ? "text-amber-300" : "text-emerald-300"}`}>{waiting.length}</span>
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-nex-muted">still waiting</span>
          <span className="ml-auto font-mono text-[10px] text-emerald-300/80">{signed} of {people.length} done</span>
        </div>
        <div className="h-1 rounded-full bg-white/10 overflow-hidden"><div className="h-full bg-emerald-400/80" style={{ width: `${(signed / total) * 100}%` }} /></div>
      </button>
      {open && (
        <div className="border-t border-white/5 px-4 pb-4 pt-2 space-y-1" data-testid={`docs-doc-people-${d.id}`}>
          <label className="flex items-center gap-1.5 text-xs text-nex-muted py-1"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} data-testid={`docs-doc-all-${d.id}`} /> Show everyone</label>
          {!list.length && <p className="text-xs text-emerald-300 py-1">Everyone has this one.</p>}
          {list.map((p) => {
            const c = p.cells[d.id]; const k = `${p.id}:${d.id}`;
            const [, tone] = c ? MARK[c.status] || ["?", ""] : ["–", "text-nex-muted"];
            return (
              <div key={p.id} data-testid={`docs-grid-row-${p.id}-${d.id}`}>
                <div className="flex items-center gap-2 py-1.5">
                  <button type="button" onClick={() => setMenu(menu === k ? null : k)} data-testid={`docs-cell-${p.id}-${d.id}`} className="flex-1 min-w-0 text-left">
                    <span className="block text-sm text-nex-silver truncate">{p.name}</span>
                    <span className={`block text-[11px] ${tone}`}>{c ? STATUS_TEXT[c.status] || c.status : "Not sent yet"}</span>
                  </button>
                  {aud === "resident" && <OpenResidentButton residentId={p.id} name={p.name} />}
                </div>
                {menu === k && <CellMenu inline cell={c} doc={d} person={p} canExcuse={canExcuse} onClose={() => setMenu(null)} reload={reload} />}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
