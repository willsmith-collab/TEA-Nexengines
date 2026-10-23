import React, { useEffect, useRef, useState } from "react";
import { Archive, Check, FileUp, Plus, RotateCcw, Trash2, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnGreen, btnRed, Chip, Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { STATUS_CHIP } from "@/components/nds/windows/finance/flow/StatementList";
import { SplitAdd } from "@/components/nds/windows/finance/flow/SplitAdd";

const STATE = { diff: ["yellow", "Different"], pdf_only: ["blue", "Missing in app"], app_only: ["red", "Not in PDF"], match: ["green", "Matches"] };
const TYPE = { paycheck: "Paycheck", move: "Resident money", landlord: "Landlord check", spend: "Program / staff spending" };
const FIELD = { gross: "Gross", rent: "Rent", cm: "Case mgmt", savings: "Savings", payout: "Payout", amount: "Amount" };
const TABS = [["todo", "Needs action"], ["match", "Matches"], ["resolved", "Resolved"]];

function Values({ it }) {
  const keys = Object.keys(it.pdf || it.app || {}).filter((k) => FIELD[k]);
  const bad = new Set((it.diffs || []).map((d) => d.field));
  return (
    <div className="grid grid-cols-[auto_1fr_1fr] gap-x-4 gap-y-0.5 text-xs font-mono">
      <span /><span className="text-nex-muted">PDF</span><span className="text-nex-muted">App</span>
      {keys.map((k) => (
        <React.Fragment key={k}>
          <span className="text-nex-muted">{FIELD[k]}</span>
          <span className={bad.has(k) ? "text-violet-200" : "text-nex-silver"}>{it.pdf && k in it.pdf ? money(it.pdf[k]) : "—"}</span>
          <span className={bad.has(k) ? "text-yellow-200" : "text-nex-silver"}>{it.app && k in it.app ? money(it.app[k]) : "—"}</span>
        </React.Fragment>))}
    </div>
  );
}

const addable = (it) => it.state === "pdf_only" && (it.type !== "paycheck" || it.pdf?.gross !== undefined);


/** Run one action on many selected lines; reports what worked. */
function BulkBar({ sel, rows, sid, onDone, onClear, onAll }) {
  const [busy, setBusy] = useState(false);
  const picked = rows.filter((it) => sel.has(it.key));
  const groups = { use_pdf: picked.filter((it) => it.state === "diff"), add: picked.filter((it) => addable(it) && !it.needs_pick), archive: picked.filter((it) => it.state === "app_only"), delete: picked.filter((it) => it.state === "app_only"), keep: picked };
  const run = async (action) => {
    const list = groups[action];
    let note = "";
    if (action === "delete" && window.prompt(`Permanently delete ${list.length} app record(s)? Type DELETE to confirm.`, "") !== "DELETE") return;
    if (action === "archive" || action === "keep") { note = window.prompt(`${action === "keep" ? "Keep" : "Archive"} ${list.length} line(s). Reason (optional):`, ""); if (note === null) return; }
    setBusy(true);
    let ok = 0;
    const fails = [];
    for (const it of list) {
      try { await finApi.post(`/statements/${sid}/act`, { key: it.key, action, note }); ok += 1; } catch (e) { fails.push(`${it.resident || it.label}: ${finErr(e)}`); }
    }
    setBusy(false);
    if (ok) toast.success(`${ok} line(s) done`);
    if (fails.length) toast.error(`${fails.length} couldn't be done · ${fails[0]}`);
    onClear();
    onDone();
  };
  const b = (action, cls, icon, text) => <button type="button" disabled={busy || !groups[action].length} onClick={() => run(action)} data-testid={`stmt-bulk-${action}`} className={`${cls} inline-flex items-center gap-1`}>{icon}{text} · {groups[action].length}</button>;
  return (
    <div data-testid="stmt-bulk-bar" className="sm:sticky sm:top-0 z-10 p-3 rounded-md border border-nex-gold/30 bg-[#0b0d12]/95 backdrop-blur flex flex-wrap items-center gap-2">
      <span className="text-xs text-nex-silver font-mono" data-testid="stmt-bulk-count">{picked.length} selected</span>
      <button type="button" onClick={onAll} data-testid="stmt-bulk-all" className="text-[11px] text-nex-gold hover:underline">Select all shown</button>
      {picked.length > 0 && <button type="button" onClick={onClear} data-testid="stmt-bulk-clear" className="text-[11px] text-nex-muted hover:underline">Clear</button>}
      <div className="flex flex-wrap gap-2 ml-auto">
        {b("use_pdf", btnGreen, <Wand2 className="h-3 w-3" />, "Use PDF")}
        {b("add", btnGreen, <Plus className="h-3 w-3" />, "Add")}
        {b("archive", btnGold, <Archive className="h-3 w-3" />, "Archive")}
        {b("delete", btnRed, <Trash2 className="h-3 w-3" />, "Delete")}
        {b("keep", btnGold, <Check className="h-3 w-3" />, "Keep")}
      </div>
    </div>
  );
}

function Item({ it, sid, onDone, checked, onCheck, residents }) {
  const [busy, setBusy] = useState(false);
  const [split, setSplit] = useState(false);
  const [tone, label] = STATE[it.state];
  const run = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); onDone(); } catch (e) { toast.error(finErr(e)); } finally { setBusy(false); } };
  const act = (action, ok, note = "") => run(() => finApi.post(`/statements/${sid}/act`, { key: it.key, action, note }), ok);
  const archive = () => {
    const note = window.prompt("Archive this app record? It comes out of balances. Reason (optional):", "");
    if (note === null) return;
    act("archive", "Archived", note);
  };
  const remove = () => {
    if (window.prompt("Permanently delete this app record? Type DELETE to confirm.", "") !== "DELETE") return;
    act("delete", "Deleted");
  };
  const b = (cls, testid, icon, text, onClick) => <button type="button" disabled={busy} onClick={onClick} data-testid={`${testid}-${it.key}`} className={`${cls} inline-flex items-center gap-1`}>{icon}{text}</button>;
  return (
    <div data-testid={`stmt-item-${it.key}`} className={`p-4 rounded-md border bg-white/[0.02] space-y-2.5 min-w-0 ${it.resolved ? "border-white/10 opacity-70" : it.state === "match" ? "border-emerald-400/20" : "border-white/15"}`}>
      <div className="flex flex-wrap items-center gap-2">
        {onCheck && <input type="checkbox" checked={checked} onChange={() => onCheck(it.key)} data-testid={`stmt-check-${it.key}`} className="h-4 w-4 accent-[#c9a961] cursor-pointer" />}
        <Chip tone={tone}>{label}</Chip><span className="text-[10px] font-mono uppercase tracking-[0.14em] text-nex-muted">{it.app?.kind === "invoice" ? "Labor invoice" : TYPE[it.type]}</span>
        {it.reference && <span className="text-[10px] font-mono text-nex-muted">#{it.reference}</span>}<span className="ml-auto text-[11px] font-mono text-nex-muted">{it.date || "—"}</span></div>
      <div className="text-sm text-nex-silver break-words">{it.resident && <span className="font-semibold">{it.resident} · </span>}{it.app?.label && it.state === "app_only" ? it.app.label : it.label}</div>
      {["split", "invoice"].includes(it.app?.kind) && <div className="text-[11px] text-emerald-200/90" data-testid={`stmt-split-label-${it.key}`}>{it.app.label}</div>}
      {it.note && <div className="text-[11px] text-sky-200/80">{it.note}</div>}
      {it.needs_pick && !it.resolved && <div className="text-[11px] text-orange-200/90" data-testid={`stmt-needs-pick-${it.key}`}>{it.suggest?.length > 1 ? `Names ${it.suggest.length} residents — split it between them` : it.suggest?.length ? `Not an exact name — check it's ${it.suggest[0].name}` : "No resident with this name — pick who it belongs to"}</div>}
      <Values it={it} />
      {it.resolved ? <div className="flex items-center gap-2 text-[11px] text-nex-muted">Kept as is by {it.resolved.by?.name || "—"}{it.resolved.note ? ` · ${it.resolved.note}` : ""}
        {b(btnGold, "stmt-reopen", <RotateCcw className="h-3 w-3" />, "Reopen", () => act("reopen", "Reopened"))}</div>
        : it.state !== "match" && <div className="flex flex-wrap gap-2 pt-1 border-t border-white/5">
          {it.state === "diff" && it.app?.kind !== "invoice" && b(btnGreen, "stmt-use-pdf", <Wand2 className="h-3 w-3" />, "Use PDF amounts", () => act("use_pdf", "Updated to match the PDF"))}
          {addable(it) && !split && b(btnGreen, "stmt-add", <Plus className="h-3 w-3" />, it.needs_pick ? "Add to app · pick resident" : "Add to app", () => (it.needs_pick ? setSplit(true) : act("add", "Added from the PDF")))}
          {split && <SplitAdd it={it} sid={sid} residents={residents} onDone={onDone} onCancel={() => setSplit(false)} />}
          {it.state === "app_only" && b(btnGold, "stmt-archive", <Archive className="h-3 w-3" />, "Archive", archive)}
          {it.state === "app_only" && b(btnRed, "stmt-delete", <Trash2 className="h-3 w-3" />, "Delete", remove)}
          {b(btnGold, "stmt-keep", <Check className="h-3 w-3" />, "Keep as is", () => { const n = window.prompt("Why keep it as is? (optional)", ""); if (n !== null) act("keep", "Marked as reviewed", n); })}
        </div>}
    </div>
  );
}

/** Replace with a corrected PDF (same month) or delete the uploaded statement. */
function FileTools({ d, onReplaced, onDeleted }) {
  const ref = useRef(null);
  const [busy, setBusy] = useState(false);
  const replace = async (file) => {
    if (!file) return;
    if (!window.confirm(`Replace "${d.filename}" with "${file.name}"? The current upload and its review notes are deleted, and ${d.header.month}'s cards follow the new PDF once it's read. Records you already added or fixed stay in the app.`)) { ref.current.value = ""; return; }
    setBusy(true);
    try { const n = await finApi.upload(`/statements/${d.id}/replace`, file); toast.success("Corrected PDF uploaded · reading it now"); onReplaced?.(n.id); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); if (ref.current) ref.current.value = ""; }
  };
  const remove = async () => {
    if (window.prompt(`Delete the uploaded ${d.header.month} statement "${d.filename}"?$ ${d.header.month}'s cards go back to the app's own records. Records you already added or fixed stay. Type DELETE to confirm.`, "") !== "DELETE") return;
    setBusy(true);
    try { await finApi.del(`/statements/${d.id}`); toast.success("Statement deleted"); onDeleted?.(); } catch (e) { toast.error(finErr(e)); setBusy(false); }
  };
  return (
    <div className="flex flex-wrap gap-2">
      <input ref={ref} type="file" accept="application/pdf" className="hidden" onChange={(e) => replace(e.target.files?.[0])} data-testid="stmt-replace-file" />
      <button type="button" disabled={busy || d.status === "reading"} onClick={() => ref.current?.click()} data-testid="stmt-replace" className={`${btnGold} inline-flex items-center gap-1`}><FileUp className="h-3 w-3" />{busy ? "Working…" : "Replace with corrected PDF"}</button>
      <button type="button" disabled={busy} onClick={remove} data-testid="stmt-delete-file" className={`${btnRed} inline-flex items-center gap-1`}><Trash2 className="h-3 w-3" /> Delete upload</button>
    </div>
  );
}

/** One uploaded statement: every line vs the app, with fix tools. */
export function StatementReview({ id, onReplaced, onDeleted }) {
  const [s, load] = useLoad(() => finApi.get(`/statements/${id}`), [id]);
  const [tab, setTab] = useState("todo");
  const [type, setType] = useState("all");
  const [sel, setSel] = useState(new Set());
  const toggle = (k) => setSel((p) => { const n = new Set(p); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const reading = s.data?.status === "reading";
  useEffect(() => { if (!reading) return undefined; const t = setInterval(load, 5000); return () => clearInterval(t); }, [reading]); // eslint-disable-line react-hooks/exhaustive-deps
  if (s.loading && !s.data) return <Loading testid="stmt-loading" />;
  if (s.error) return <ErrorBox testid="stmt-error" error={s.error} onRetry={load} />;
  const d = s.data;
  const [tone, label] = STATUS_CHIP[d.status] || ["grey", d.status];
  const head = (
    <div className="flex flex-wrap items-center gap-2"><span className="text-nex-silver font-semibold">{d.header.month} · {d.filename}</span><Chip tone={tone}>{label}</Chip>
      {d.header.cash_in != null && <span className="text-xs text-nex-muted font-mono ml-auto">Cash in {money(d.header.cash_in)} · cash out {money(d.header.cash_out)} · {d.line_count} lines read</span>}</div>);
  const tools = <FileTools d={d} onReplaced={onReplaced} onDeleted={onDeleted} />;
  if (d.status !== "ready") return <div className="space-y-4" data-testid="stmt-review">{head}{tools}{d.status === "reading" ? <Loading testid="stmt-reading" label="AI is reading every line of the PDF — this takes a few minutes…" /> : <ErrorBox testid="stmt-failed" error={{ message: d.error }} />}
    {(d.status === "failed" || Date.now() - new Date(d.created_at).getTime() > 6 * 60 * 1000) && <button type="button" data-testid="stmt-reread" className={`${btnGold} inline-flex items-center gap-1`}
      onClick={async () => { try { await finApi.post(`/statements/${d.id}/reread`, {}); toast.success("Reading it again"); load(); } catch (e) { toast.error(finErr(e)); } }}><RotateCcw className="h-3 w-3" />Read it again</button>}</div>;
  const c = d.counts || {};
  const open = (c.diff || 0) + (c.pdf_only || 0) + (c.app_only || 0);
  const lock = async (on) => { try { await finApi.post(`/statements/${id}/${on ? "lock" : "unlock"}`, {}); toast.success(on ? `${d.header.month} locked and closed` : "Unlocked · cards still follow this PDF"); load(); } catch (e) { toast.error(finErr(e)); } };
  const rows = d.items.filter((it) => (tab === "resolved" ? it.resolved : tab === "match" ? it.state === "match" && !it.resolved : it.state !== "match" && !it.resolved) && (type === "all" || it.type === type));
  return (
    <div className="space-y-4" data-testid="stmt-review">
      {head}
      {tools}
      <div data-testid="stmt-lock-box" className={`p-3 rounded-md border flex flex-wrap items-center gap-3 ${d.locked ? "border-emerald-400/30 bg-emerald-500/[0.05]" : "border-white/10 bg-white/[0.02]"}`}>
        <span className="text-xs text-nex-silver flex-1 min-w-[200px]">{d.locked ? `Locked · ${d.header.month} is closed. Every Finance Report card for it (month or week view) is built from this statement.` : `Every Finance Report card for ${d.header.month} is already built from this PDF. ${open ? `Finish the ${open} line(s) in Needs action so the app's own records match too, then lock to close the month.` : "All lines are done — lock to close the month."}`}</span>
        {d.locked ? <button type="button" onClick={() => lock(false)} data-testid="stmt-unlock" className={btnGold}>Unlock</button>
          : <button type="button" disabled={open > 0} onClick={() => lock(true)} data-testid="stmt-lock" className={btnGreen}>Lock {d.header.month} to this PDF</button>}
      </div>
      {d.skipped_payroll > 0 && <div className="text-xs text-nex-muted" data-testid="stmt-skipped-payroll">{d.skipped_payroll} staff payroll line{d.skipped_payroll > 1 ? "s" : ""} at $15/hr left out — staff payroll isn't added to the app.</div>}
      {d.warnings?.length > 0 && <div className="p-3 rounded-md border border-yellow-400/30 bg-yellow-500/[0.06] text-xs text-yellow-200 space-y-0.5" data-testid="stmt-warnings">{d.warnings.map((w) => <div key={w}>{w}</div>)}</div>}
      <div className="grid gap-3 grid-cols-2 sm:grid-cols-4">{["diff", "pdf_only", "app_only", "match"].map((k) => (
        <div key={k} className="p-3 rounded-md border border-white/10 bg-white/[0.03]" data-testid={`stmt-count-${k}`}><div className="nds-label-dim text-[9px]">{STATE[k][1]}</div><div className="font-mono text-xl text-nex-silver">{c[k] || 0}</div></div>))}</div>
      <div className="flex flex-wrap gap-2">
        {TABS.map(([k, l]) => <button key={k} type="button" onClick={() => setTab(k)} data-testid={`stmt-tab-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${tab === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}{k === "resolved" ? ` · ${c.resolved || 0}` : ""}</button>)}
        <select value={type} onChange={(e) => setType(e.target.value)} data-testid="stmt-type-filter" className="ml-auto [color-scheme:dark] bg-black/40 border border-white/10 text-nex-silver text-xs px-2 py-1.5 rounded-sm">
          <option value="all">All kinds</option>{Object.entries(TYPE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      </div>
      {tab === "todo" && rows.length > 0 && <BulkBar sel={sel} rows={rows} sid={id} onDone={load} onClear={() => setSel(new Set())} onAll={() => setSel(new Set(rows.map((it) => it.key)))} />}
      {!rows.length ? <Empty testid="stmt-empty">{tab === "todo" ? "Nothing left to fix — the app matches this statement." : "Nothing here."}</Empty>
        : <div className="grid gap-2.5 lg:grid-cols-2">{rows.map((it) => <Item key={it.key} it={it} sid={id} residents={d.residents || []} onDone={load} checked={sel.has(it.key)} onCheck={tab === "todo" ? toggle : null} />)}</div>}
    </div>
  );
}
