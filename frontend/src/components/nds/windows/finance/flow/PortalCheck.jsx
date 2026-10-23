import React, { useRef, useState } from "react";
import { Archive, ArrowRight, Ban, Check, ChevronDown, Plus, RotateCcw, Upload, Wrench, Receipt } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, btnGreen, btnRed, Chip, Empty, ErrorBox, Loading, useLoad, when } from "@/components/nds/windows/finance/parts";

const STATE = { diff: ["yellow", "Different"], report_only: ["blue", "Missing in app"], app_only: ["red", "Not in report"], lines: ["orange", "Resident lines differ"], match: ["green", "Matches"] };
const TABS = [["todo", "Needs action"], ["match", "Matches"], ["resolved", "Resolved"]];
const ACTS = { use_report: ["Use report", btnGreen, Wrench], add: ["Add to app", btnGreen, Plus], void: ["Void", btnRed, Ban], archive: ["Archive", btnGold, Archive], keep: ["Keep as is", btnGold, Check] };
const actionsFor = (it) => (it.resolved ? [] : { diff: ["use_report", "keep"], report_only: ["add", "keep"], app_only: ["void", "archive", "keep"], lines: ["keep"], match: [] }[it.state]);
const show = (k, v) => (v == null ? "—" : k === "total" ? money(v) : String(v));

/** Home card: open the employer invoice report check. */
export const PortalCard = ({ onOpen }) => (
  <button type="button" onClick={onOpen} data-testid="flow-open-portal" className="w-full text-left p-5 rounded-md border border-sky-300/30 bg-sky-400/[0.05] hover:bg-sky-400/10 transition-colors flex items-center gap-4">
    <Receipt className="h-6 w-6 text-sky-200" />
    <div className="flex-1"><div className="text-nex-silver font-semibold">Employer invoice report check</div><div className="text-xs text-nex-muted">Upload the Landlord Portal full ledger — every labor invoice, resident line and receipt; it's the source of truth</div></div>
    <ArrowRight className="h-4 w-4 text-sky-200" />
  </button>
);

/** Upload the portal ledger PDF and pick one to review. */
export function PortalList({ from, to, onOpen }) {
  const [s, load] = useLoad(() => finApi.get("/portal-reports"), []);
  const [all, setAll] = useState(false);
  const items = (s.data?.items || []).filter((x) => all || ((x.header?.range_start || "") <= to && (x.header?.range_end || "9999") >= from));
  const hidden = (s.data?.items || []).length - items.length;
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);
  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    try { const d = await finApi.upload("/portal-reports", file); toast.success(`Read ${d.header.invoices?.total ?? ""} invoices`); load(); onOpen(d); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); if (ref.current) ref.current.value = ""; }
  };
  return (
    <div className="space-y-5" data-testid="flow-portal">
      <div className="p-5 rounded-md border border-dashed border-sky-300/40 bg-sky-400/[0.04] space-y-3">
        <div className="text-nex-silver font-semibold">Upload the employer invoice report</div>
        <p className="text-xs text-nex-muted">Use the "Landlord Portal — Full Transaction Ledger" PDF. Every invoice is matched to the app by its invoice number. Nothing changes until you act on an invoice.</p>
        <input ref={ref} type="file" accept="application/pdf" className="hidden" onChange={(e) => upload(e.target.files?.[0])} data-testid="flow-portal-file" />
        <button type="button" disabled={busy} onClick={() => ref.current?.click()} data-testid="flow-portal-upload" className={`${btnGold} inline-flex items-center gap-1.5`}><Upload className="h-3.5 w-3.5" />{busy ? "Reading…" : "Choose PDF"}</button>
      </div>
      {s.loading && !s.data ? <Loading testid="flow-portal-loading" /> : s.error ? <ErrorBox testid="flow-portal-error" error={s.error} onRetry={load} />
        : !items.length ? <Empty testid="flow-portal-empty">No report covers {from} → {to}.{hidden ? " " : ""}{hidden ? <button type="button" onClick={() => setAll(true)} data-testid="flow-portal-show-all" className="text-nex-gold hover:underline">Show all {hidden}</button> : null}</Empty>
          : <div className="grid gap-2.5 sm:grid-cols-2">{items.map((x) => (
            <button key={x.id} type="button" onClick={() => onOpen(x)} data-testid={`flow-portal-${x.id}`} className="text-left p-4 rounded-md border border-white/10 bg-white/[0.02] hover:border-nex-gold/40 transition-colors space-y-1.5 min-w-0">
              <div className="text-nex-silver font-medium truncate">{x.header.range_start} → {x.header.range_end} · {x.filename}</div>
              <div className="text-[11px] text-nex-muted font-mono">{x.header.invoices?.total} invoices · uploaded {when(x.created_at)} · {x.uploaded_by?.name || "—"}</div>
            </button>))}</div>}
    </div>
  );
}

function Lines({ it, onFix }) {
  const [open, setOpen] = useState(false);
  const ld = it.line_diffs || [];
  return (
    <div className="text-xs">
      <button type="button" onClick={() => setOpen(!open)} data-testid={`portal-lines-${it.key}`} className="inline-flex items-center gap-1 text-[11px] text-nex-gold hover:underline">
        <ChevronDown className={`h-3 w-3 transition-transform ${open ? "rotate-180" : ""}`} />{(it.lines || []).length} resident line(s){it.receipts?.length ? ` · ${it.receipts.length} receipt(s)` : ""}</button>
      {open && <div className="mt-1.5 space-y-0.5">
        {(it.lines || []).map((l, i) => <div key={i} className="flex gap-2 text-nex-muted"><span className="flex-1 truncate">{l.resident}{l.position ? ` · ${l.position}` : ""}{l.hours != null ? ` · ${l.hours}h${l.ot ? ` + ${l.ot} OT` : ""}` : ""}</span><span className="font-mono text-nex-silver">{money(l.billed)}</span></div>)}
        {(it.receipts || []).map((r, i) => <div key={`r${i}`} className="flex gap-2 text-nex-muted"><span className="flex-1 truncate">Receipt {r.received} · {r.status}</span><span className="font-mono">{money(r.amount)}</span></div>)}
      </div>}
      {ld.length > 0 && <div className="mt-1.5 p-2 rounded border border-orange-400/30 bg-orange-500/[0.05] space-y-0.5" data-testid={`portal-line-diffs-${it.key}`}>
        <div className="text-[11px] text-orange-200">Resident lines differ — fix each one when you're ready (Use report doesn't change them)</div>
        {ld.map((d, i) => <div key={i} className="flex flex-wrap items-center gap-2 font-mono text-[11px]"><span className="flex-1 min-w-[8rem] truncate text-nex-silver font-sans">{d.resident}</span>
          <span className="text-violet-200">report {d.report == null ? "—" : `${money(d.report)}${d.hours?.[0] != null ? ` · ${d.hours[0]}h` : ""}`}</span>
          <span className="text-yellow-200">app {d.app == null ? "—" : `${money(d.app)}${d.hours?.[1] != null ? ` · ${d.hours[1]}h` : ""}`}</span>
          {onFix && <button type="button" onClick={() => onFix(i, d)} data-testid={`portal-fix-line-${it.key}-${i}`} className="font-sans text-[10px] px-2 py-0.5 rounded-sm border border-emerald-400/40 text-emerald-200 hover:bg-emerald-500/10">
            {d.report == null ? "Remove from app" : d.app == null ? "Add line" : "Use report line"}</button>}</div>)}
      </div>}
    </div>
  );
}

function Item({ it, run, checked, onCheck, fixLine }) {
  const [tone, label] = STATE[it.state];
  const v = it.report || it.app;
  return (
    <div data-testid={`portal-item-${it.key}`} className={`p-4 rounded-md border bg-white/[0.02] space-y-2.5 min-w-0 ${it.resolved ? "border-white/10 opacity-70" : it.state === "match" ? "border-emerald-400/20" : "border-white/15"}`}>
      <div className="flex flex-wrap items-center gap-2">
        {onCheck && <input type="checkbox" checked={checked} onChange={() => onCheck(it.key)} data-testid={`portal-box-${it.key}`} className="h-4 w-4 accent-[#c9a961] cursor-pointer" />}
        <Chip tone={tone}>{label}</Chip><span className="font-mono text-xs text-nex-silver">#{it.invoice_number}</span>
        <span className="ml-auto font-mono text-sm text-nex-silver">{money(v.total)}</span></div>
      <div className="text-sm text-nex-silver break-words"><span className="font-semibold">{v.vendor || "—"}</span><span className="text-nex-muted"> · issued {v.issued || "—"} · {v.status}{it.void_reason ? ` (${it.void_reason})` : ""}</span></div>
      {it.diffs?.length > 0 && <div className="grid grid-cols-[auto_1fr_1fr] gap-x-4 gap-y-0.5 text-xs font-mono">
        <span /><span className="text-nex-muted">Report</span><span className="text-nex-muted">App</span>
        {it.diffs.map((d) => <React.Fragment key={d.field}><span className="text-nex-muted">{d.label}</span><span className="text-violet-200">{show(d.field, d.report)}</span><span className="text-yellow-200">{show(d.field, d.app)}</span></React.Fragment>)}
      </div>}
      <Lines it={it} onFix={it.app?.id ? (i, d) => fixLine(it, i, d) : null} />
      {it.resolved ? <div className="flex items-center gap-2 text-[11px] text-nex-muted">Kept as is by {it.resolved.by?.name || "—"}{it.resolved.note ? ` · ${it.resolved.note}` : ""}
        <button type="button" onClick={() => run([it], "reopen")} data-testid={`portal-reopen-${it.key}`} className={`${btnGold} inline-flex items-center gap-1`}><RotateCcw className="h-3 w-3" />Reopen</button></div>
        : actionsFor(it).length > 0 && <div className="flex flex-wrap gap-2 pt-1 border-t border-white/5">{actionsFor(it).map((a) => {
          const [t, cls, Icon] = ACTS[a];
          return <button key={a} type="button" onClick={() => run([it], a)} data-testid={`portal-${a}-${it.key}`} className={`${cls} inline-flex items-center gap-1`}><Icon className="h-3 w-3" />{t}</button>;
        })}</div>}
    </div>
  );
}

function Landlord({ l }) {
  const [open, setOpen] = useState(false);
  const t = l.totals;
  const miss = l.payments.filter((p) => !p.in_app).length;
  return (
    <section data-testid="portal-landlord" className="p-4 rounded-md border border-white/10 bg-white/[0.02] space-y-2">
      <button type="button" onClick={() => setOpen(!open)} data-testid="portal-landlord-toggle" className="w-full flex flex-wrap items-center gap-3 text-left">
        <span className="text-nex-silver font-semibold flex-1">Landlord payments & Wi-Fi credits</span>
        <span className="font-mono text-xs text-nex-silver">paid {money(t.paid)} · credits {money(t.credits)}</span>
        <Chip tone={miss || l.app_only.length ? "orange" : "green"}>{miss || l.app_only.length ? `${miss} not in app · ${l.app_only.length} app-only` : "All in app"}</Chip>
        <ChevronDown className={`h-4 w-4 text-nex-muted transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      <div className="text-[11px] text-nex-muted">Rent owed to landlord uses these payments and credits through the report's end date.</div>
      {open && <div className="space-y-1 text-xs">
        {l.payments.map((p, i) => <div key={i} data-testid={`portal-landlord-pay-${i}`} className="flex gap-2"><span className="font-mono text-nex-muted w-20 shrink-0">{p.date}</span><span className="flex-1 truncate text-nex-silver">{p.property ? `${p.property} · ` : ""}{p.memo}</span><span className="font-mono">{money(p.amount)}</span>{p.in_app ? <Chip tone="green">In app</Chip> : <Chip tone="orange">Not in app</Chip>}</div>)}
        {l.reimbursables.map((r, i) => <div key={`r${i}`} className="flex gap-2"><span className="font-mono text-nex-muted w-20 shrink-0">{r.date}</span><span className="flex-1 truncate text-nex-silver">{r.description} · {r.status}</span><span className="font-mono">{money(r.amount)}</span><Chip tone="blue">Credit</Chip></div>)}
        {l.app_only.map((a) => <div key={a.id} className="flex gap-2"><span className="font-mono text-nex-muted w-20 shrink-0">{a.date}</span><span className="flex-1 truncate text-nex-silver">{a.notes || "Landlord check"}</span><span className="font-mono">{money(a.amount)}</span><Chip tone="red">Only in app</Chip></div>)}
      </div>}
    </section>
  );
}

/** Review one portal report: every invoice vs the app, with fixes and bulk actions. */
export function PortalReview({ id }) {
  const [s, load] = useLoad(() => finApi.get(`/portal-reports/${id}`), [id]);
  const [tab, setTab] = useState("todo");
  const [sel, setSel] = useState(new Set());
  const [busy, setBusy] = useState(false);
  if (s.loading && !s.data) return <Loading testid="portal-review-loading" />;
  if (s.error) return <ErrorBox testid="portal-review-error" error={s.error} onRetry={load} />;
  const d = s.data;
  const rows = d.items.filter((it) => (tab === "resolved" ? it.resolved : tab === "match" ? it.state === "match" && !it.resolved : it.state !== "match" && !it.resolved));
  const run = async (list, action) => {
    const note = action === "reopen" ? "" : window.prompt(`${ACTS[action]?.[0] || action} · ${list.length} invoice(s). Note (optional):`, "");
    if (note === null) return;
    setBusy(true);
    try {
      const r = await finApi.post(`/portal-reports/${id}/bulk`, { keys: list.map((x) => x.key), action, note });
      if (r.ok) toast.success(`${r.ok} invoice(s) done`);
      if (r.failed.length) toast.error(`${r.failed.length} couldn't be done · ${r.failed[0].error}`);
    } catch (e) { toast.error(finErr(e)); }
    setBusy(false); setSel(new Set()); load();
  };
  const fixLine = async (it, i, d) => {
    const what = d.report == null ? `Remove ${d.resident}'s line from invoice #${it.invoice_number}?` : `Set ${d.resident}'s line on #${it.invoice_number} to the report (${money(d.report)})?`;
    if (!window.confirm(what)) return;
    setBusy(true);
    try { await finApi.post(`/portal-reports/${id}/act`, { key: it.key, action: "fix_line", line: i }); toast.success("Resident line fixed"); } catch (e) { toast.error(finErr(e)); }
    setBusy(false); load();
  };
  const picked = rows.filter((it) => sel.has(it.key));
  const can = (a) => picked.filter((it) => actionsFor(it).includes(a));
  const toggle = (k) => setSel((p) => { const n = new Set(p); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const h = d.header;
  return (
    <div className={`space-y-4 ${busy ? "opacity-60 pointer-events-none" : ""}`} data-testid="portal-review">
      <div className="text-xs text-nex-muted">{d.filename} · {h.range_start} → {h.range_end} · read {d.read.invoices} invoices, billed {money(d.read.billed)} (excl. void), received {money(d.read.received)}</div>
      {d.warnings.length > 0 ? <div className="p-3 rounded-md border border-orange-400/40 bg-orange-500/[0.05] text-xs text-orange-200" data-testid="portal-warnings">{d.warnings.join(" · ")}</div>
        : <div className="p-3 rounded-md border border-emerald-400/30 bg-emerald-500/[0.05] text-xs text-emerald-200" data-testid="portal-read-ok">Every invoice, total and receipt was read and matches the report's own totals.</div>}
      <div className="grid gap-3 grid-cols-2 sm:grid-cols-5">{Object.keys(STATE).map((k) => (
        <div key={k} className="p-3 rounded-md border border-white/10 bg-white/[0.03]" data-testid={`portal-count-${k}`}><div className="nds-label-dim text-[9px]">{STATE[k][1]}</div><div className="font-mono text-xl text-nex-silver">{d.counts[k] || 0}</div></div>))}</div>
      {d.landlord && <Landlord l={d.landlord} />}
      <div className="flex flex-wrap gap-2">{TABS.map(([k, l]) => <button key={k} type="button" onClick={() => { setTab(k); setSel(new Set()); }} data-testid={`portal-tab-${k}`} className={`px-3 py-1.5 rounded-sm border font-mono text-[10px] uppercase tracking-[0.14em] ${tab === k ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted"}`}>{l}{k === "resolved" ? ` · ${d.counts.resolved || 0}` : ""}</button>)}</div>
      {tab === "todo" && rows.length > 0 && <div data-testid="portal-bulk-bar" className="p-3 rounded-md border border-nex-gold/30 bg-[#0b0d12]/95 flex flex-wrap items-center gap-2">
        <span className="text-xs text-nex-silver font-mono">{picked.length} selected</span>
        <button type="button" onClick={() => setSel(new Set(rows.map((it) => it.key)))} data-testid="portal-bulk-all" className="text-[11px] text-nex-gold hover:underline">Select all shown</button>
        <div className="flex flex-wrap gap-2 ml-auto">{["use_report", "add", "void", "archive", "keep"].map((a) => {
          const [t, cls, Icon] = ACTS[a];
          const list = can(a);
          return <button key={a} type="button" disabled={!list.length} onClick={() => run(list, a)} data-testid={`portal-bulk-${a}`} className={`${cls} inline-flex items-center gap-1 disabled:opacity-40`}><Icon className="h-3 w-3" />{t} · {list.length}</button>;
        })}</div></div>}
      {!rows.length ? <Empty testid="portal-empty">{tab === "todo" ? "Nothing left to fix — every invoice matches the report." : "Nothing here."}</Empty>
        : <div className="grid gap-2.5 lg:grid-cols-2">{rows.map((it) => <Item key={it.key} it={it} run={run} fixLine={fixLine} checked={sel.has(it.key)} onCheck={tab === "todo" ? toggle : null} />)}</div>}
    </div>
  );
}
