import React, { useState } from "react";
import { Archive, Check, RotateCcw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnRed, Chip, Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { PaycheckInline } from "@/components/nds/windows/finance/flow/PaycheckInline";
import { useFloatingWindows } from "@/lib/floatingWindows";

const STATE = { diff: ["yellow", "Different"], pdf_only: ["blue", "Missing in app"], app_only: ["red", "Not in PDF"], match: ["green", "Matches"] };
const TYPE = { paycheck: "Paycheck", override: "Old-site amount", invoice: "Labor invoice" };
const TABS = [["todo", "Needs action"], ["match", "Matches"], ["resolved", "Resolved"]];
const removable = (it) => it.state === "app_only" && ["paycheck", "override"].includes(it.app?.kind);

const ask = (action, n) => {
  if (action === "delete") return window.prompt(`Permanently delete ${n} app entr${n > 1 ? "ies" : "y"}? Type DELETE to confirm.`, "") === "DELETE" ? "" : null;
  return window.prompt(`${action === "keep" ? "Keep as is" : "Archive"} · ${n} entr${n > 1 ? "ies" : "y"}. Reason (optional):`, "");
};

function Values({ it }) {
  const bad = new Set(it.diffs || []);
  return (
    <div className="grid grid-cols-[auto_1fr_1fr] gap-x-4 gap-y-0.5 text-xs font-mono">
      <span /><span className="text-nex-muted">PDF</span><span className="text-nex-muted">App</span>
      {[["rent", "Rent"], ["cm", "Case mgmt"]].map(([k, l]) => (
        <React.Fragment key={k}><span className="text-nex-muted">{l}</span>
          <span className={bad.has(k) ? "text-violet-200" : "text-nex-silver"}>{it.pdf ? money(it.pdf[k]) : "—"}</span>
          <span className={bad.has(k) ? "text-yellow-200" : "text-nex-silver"}>{it.app ? money(it.app[k]) : "—"}</span></React.Fragment>))}
    </div>
  );
}

function InvoiceLink({ id, testid }) {
  const { openWindow } = useFloatingWindows();
  if (!id) return null;
  return <button type="button" data-testid={testid} onClick={() => openWindow("fin_invoicing", { title: "Landlord Invoicing", invoiceId: id, nonce: Date.now() })} className="text-[11px] text-nex-gold hover:underline">Open invoice</button>;
}

function FundBadge({ it }) {
  if (!it.app) return null;
  const pend = it.app.funding === "pending_employer";
  return <span className="inline-flex items-center gap-1.5" data-testid={`dues-check-funding-${it.key}`}><Chip tone={pend ? "orange" : "green"}>{pend ? "Awaiting employer" : "Received"}</Chip>{pend && <InvoiceLink id={it.app.invoice_id} testid={`dues-check-invoice-${it.key}`} />}</span>;
}

function Awaiting({ list }) {
  if (!list?.length) return null;
  return (
    <div data-testid="dues-check-awaiting" className="p-3 rounded-md border border-orange-400/30 bg-orange-500/[0.04] space-y-1 max-h-64 overflow-y-auto">
      <div className="nds-label-dim text-[9px]">Unpaid employer invoices for this month&apos;s weeks · not counted as money yet · the board uses the statement PDF for these weeks</div>
      {list.map((a, i) => <div key={i} className="flex flex-wrap items-center gap-2 text-xs text-nex-silver" data-testid={`dues-check-awaiting-${i}`}>
        <Chip tone="orange">Awaiting employer</Chip><span>{a.resident} · week ending {a.week} · {a.label}</span><span className="font-mono text-orange-200">{money(a.rent_pending)} rent · {money(a.cm_pending)} CM</span>
        <InvoiceLink id={a.invoice_id} testid={`dues-check-awaiting-invoice-${i}`} /></div>)}
    </div>
  );
}

function Item({ it, run, checked, onCheck, onDone }) {
  const [tone, label] = STATE[it.state];
  const b = (cls, action, icon, text) => <button type="button" onClick={() => run([it], action)} data-testid={`dues-check-${action}-${it.key}`} className={`${cls} inline-flex items-center gap-1`}>{icon}{text}</button>;
  return (
    <div data-testid={`dues-check-item-${it.key}`} className={`p-4 rounded-md border bg-white/[0.02] space-y-2.5 min-w-0 ${it.resolved ? "border-white/10 opacity-70" : it.state === "match" ? "border-emerald-400/20" : "border-white/15"}`}>
      <div className="flex flex-wrap items-center gap-2">
        {onCheck && <input type="checkbox" checked={checked} onChange={() => onCheck(it.key)} data-testid={`dues-check-box-${it.key}`} className="h-4 w-4 accent-[#c9a961] cursor-pointer" />}
        <Chip tone={tone}>{label}</Chip><FundBadge it={it} /><span className="text-[10px] font-mono uppercase tracking-[0.14em] text-nex-muted">{TYPE[it.type] || it.type}</span>
        {it.reference && <span className="text-[10px] font-mono text-nex-muted">#{it.reference}</span>}<span className="ml-auto text-[11px] font-mono text-nex-muted">{it.app?.week ? `week ending ${it.app.week}` : it.date || "—"}</span></div>
      <div className="text-sm text-nex-silver break-words"><span className="font-semibold">{it.resident} · </span>{it.label}</div>
      <Values it={it} />
      {it.state === "pdf_only" && <div className="text-[11px] text-sky-200/80">Add this paycheck from the Monthly statement check, then come back.</div>}
      {it.app?.kind === "invoice" && it.state !== "match" && <div className="text-[11px] text-sky-200/80">Comes from an employer labor invoice — fix or void it on the invoice.</div>}
      {it.resolved ? <div className="flex items-center gap-2 text-[11px] text-nex-muted">Kept as is by {it.resolved.by?.name || "—"}{it.resolved.note ? ` · ${it.resolved.note}` : ""}{b(btnGold, "reopen", <RotateCcw className="h-3 w-3" />, "Reopen")}</div>
        : it.state !== "match" && <div className="flex flex-wrap gap-2 pt-1 border-t border-white/5">
          {it.state === "diff" && it.app?.kind === "paycheck" && <PaycheckInline pid={it.app.id} onDone={onDone} />}
          {removable(it) && b(btnGold, "archive", <Archive className="h-3 w-3" />, it.app.kind === "paycheck" ? "Archive paycheck" : "Archive")}
          {removable(it) && b(btnRed, "delete", <Trash2 className="h-3 w-3" />, "Delete")}
          {b(btnGold, "keep", <Check className="h-3 w-3" />, "Keep as is")}
        </div>}
    </div>
  );
}

function Totals({ t }) {
  const box = (k, l) => {
    const gap = Math.round((t[`app_${k}`] - t[`pdf_${k}`]) * 100) / 100;
    return (
      <div key={k} data-testid={`dues-check-total-${k}`} className={`p-4 rounded-md border ${gap ? "border-orange-400/40 bg-orange-500/[0.05]" : "border-emerald-400/30 bg-emerald-500/[0.05]"}`}>
        <div className="nds-label-dim text-[9px]">{l} · month</div>
        <div className="font-mono text-sm text-nex-silver mt-1">PDF {money(t[`pdf_${k}`])} · App {money(t[`app_${k}`])}</div>
        <div className={`font-mono text-lg ${gap ? "text-orange-200" : "text-emerald-300"}`}>{gap ? `${gap > 0 ? "+" : "−"}${money(Math.abs(gap))} in the app` : "Matches"}</div>
        {t[`app_${k}_received`] != null && <div className="text-[11px] text-nex-muted mt-1" data-testid={`dues-check-funding-total-${k}`}>Of the app&apos;s {money(t[`app_${k}`])}: received {money(t[`app_${k}_received`])} · awaiting employer {money(t[`app_${k}_pending`])}{t[`app_${k}_invoice_pending`] > 0 ? ` · plus ${money(t[`app_${k}_invoice_pending`])} on unpaid employer invoices (not counted until paid)` : ""}</div>}
      </div>);
  };
  return <div className="grid gap-3 sm:grid-cols-2">{box("rent", "Rent collected")}{box("cm", "Case mgmt collected")}</div>;
}

/** Rent & case management for one month: every app entry that counts, side by side with the statement PDF. */
export function DuesCheck({ month }) {
  const [s, load] = useLoad(() => finApi.get("/flow/dues-check", { month }), [month]);
  const [tab, setTab] = useState("todo");
  const [sel, setSel] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const [fund, setFund] = useState("all");
  if (s.loading && !s.data) return <Loading testid="dues-check-loading" />;
  if (s.error) return <ErrorBox testid="dues-check-error" error={s.error} onRetry={load} />;
  const d = s.data;
  if (!d.statement) return <Empty testid="dues-check-no-pdf">No statement PDF uploaded for {month} yet. Upload it in Monthly statement check first.</Empty>;
  const c = d.counts;
  const rows = d.items.filter((it) => (tab === "resolved" ? it.resolved : tab === "match" ? it.state === "match" && !it.resolved : it.state !== "match" && !it.resolved))
    .filter((it) => fund === "all" || (it.app && (fund === "pending" ? it.app.funding === "pending_employer" : it.app.funding !== "pending_employer")));
  const run = async (list, action) => {
    const note = action === "reopen" ? "" : ask(action, list.length);
    if (note === null) return;
    setBusy(true);
    let ok = 0;
    const fails = [];
    for (const it of list) {
      try { await finApi.post("/flow/dues-check/act", { month, key: it.key, action, note }); ok += 1; } catch (e) { fails.push(`${it.resident}: ${finErr(e)}`); }
    }
    setBusy(false);
    if (ok) toast.success(`${ok} entr${ok > 1 ? "ies" : "y"} done`);
    if (fails.length) toast.error(`${fails.length} couldn't be done · ${fails[0]}`);
    setSel(new Set());
    load();
  };
  const picked = rows.filter((it) => sel.has(it.key));
  const toggle = (k) => setSel((p) => { const n = new Set(p); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const bulk = (action, cls, icon, text, list) => <button type="button" disabled={busy || !list.length} onClick={() => run(list, action)} data-testid={`dues-check-bulk-${action}`} className={`${cls} inline-flex items-center gap-1`}>{icon}{text} · {list.length}</button>;
  return (
    <div className={`space-y-4 ${busy ? "opacity-60 pointer-events-none" : ""}`} data-testid="dues-check">
      <div className="text-xs text-nex-muted">Compared with <span className="text-nex-silver">{d.statement.filename}</span>{" — the Finance Report already uses the PDF numbers"}. Archive or delete what isn't in the PDF so the app's own records match it too.</div>
      <Totals t={d.totals} />
      <Awaiting list={d.awaiting} />
      <div className="flex flex-wrap gap-1.5" data-testid="dues-check-funding-filter">{[["all", "All entries"], ["received", "Received"], ["pending", "Awaiting employer"]].map(([k, l]) => (
        <button key={k} type="button" onClick={() => setFund(k)} aria-pressed={fund === k} data-testid={`dues-check-fund-${k}`} className={`px-2.5 py-1 rounded-full border font-mono text-[9px] uppercase tracking-[0.14em] ${fund === k ? "border-nex-gold text-nex-gold" : "border-white/10 text-nex-muted"}`}>{l}</button>))}</div>
      <div className="grid gap-3 grid-cols-2 sm:grid-cols-4">{["app_only", "diff", "pdf_only", "match"].map((k) => (
        <div key={k} className="p-3 rounded-md border border-white/10 bg-white/[0.03]" data-testid={`dues-check-count-${k}`}><div className="nds-label-dim text-[9px]">{STATE[k][1]}</div><div className="font-mono text-xl text-nex-silver">{c[k] || 0}</div></div>))}</div>
      <div className="flex flex-wrap gap-2">{TABS.map(([k, l]) => <button key={k} type="button" onClick={() => { setTab(k); setSel(new Set()); }} data-testid={`dues-check-tab-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${tab === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}{k === "resolved" ? ` · ${c.resolved || 0}` : ""}</button>)}</div>
      {tab === "todo" && rows.length > 0 && <div data-testid="dues-check-bulk-bar" className="p-3 rounded-md border border-nex-gold/30 bg-[#0b0d12]/95 flex flex-wrap items-center gap-2">
        <span className="text-xs text-nex-silver font-mono">{picked.length} selected</span>
        <button type="button" onClick={() => setSel(new Set(rows.map((it) => it.key)))} data-testid="dues-check-bulk-all" className="text-[11px] text-nex-gold hover:underline">Select all shown</button>
        <div className="flex flex-wrap gap-2 ml-auto">
          {bulk("archive", btnGold, <Archive className="h-3 w-3" />, "Archive", picked.filter(removable))}
          {bulk("delete", btnRed, <Trash2 className="h-3 w-3" />, "Delete", picked.filter(removable))}
          {bulk("keep", btnGold, <Check className="h-3 w-3" />, "Keep", picked)}
        </div></div>}
      {!rows.length ? <Empty testid="dues-check-empty">{tab === "todo" ? "Nothing left to fix — rent and case management match the PDF." : "Nothing here."}</Empty>
        : <div className="grid gap-2.5 lg:grid-cols-2">{rows.map((it) => <Item key={it.key} it={it} run={run} onDone={load} checked={sel.has(it.key)} onCheck={tab === "todo" ? toggle : null} />)}</div>}
    </div>
  );
}
