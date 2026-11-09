import React, { useEffect, useState } from "react";
import { FileDown, Loader2, PiggyBank, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const PERIODS = [["week", "Week"], ["month", "Month"], ["year", "Year"], ["custom", "Custom"]];

export function rangeFor(kind, anchor) {
  const a = new Date(`${anchor}T12:00:00`);
  if (kind === "week") { const s = new Date(a); s.setDate(a.getDate() - ((a.getDay() + 1) % 7)); const e = new Date(s); e.setDate(s.getDate() + 6); return [iso(s), iso(e)]; }
  if (kind === "month") return [iso(new Date(a.getFullYear(), a.getMonth(), 1)), iso(new Date(a.getFullYear(), a.getMonth() + 1, 0))];
  return [iso(new Date(a.getFullYear(), 0, 1)), iso(new Date(a.getFullYear(), 11, 31))];
}

function Budgets({ onSaved }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { finApi.get("/spend-report/categories").then((r) => setD({ cats: r.categories, b: Object.fromEntries(r.categories.map((c) => [c, r.budgets[c] ?? ""])) })).catch((e) => toast.error(finErr(e))); }, []);
  if (!d) return <Loader2 className="h-4 w-4 animate-spin text-nex-gold" />;
  const save = async () => {
    setBusy(true);
    try { await finApi.post("/spend-report/budgets", { budgets: Object.fromEntries(Object.entries(d.b).map(([k, v]) => [k, Number(v) || 0])) }); toast.success("Monthly budgets saved"); onSaved(); }
    catch (e) { toast.error(finErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-2" data-testid="spend-budgets">
      <p className="text-[11px] text-nex-muted">Monthly budget per category. Leave blank for no budget. The report scales it to the period you pick.</p>
      <div className="grid gap-2 grid-cols-2 sm:grid-cols-3 lg:grid-cols-4">{d.cats.map((c) => (
        <label key={c} className="space-y-1"><span className="nds-label-dim text-[9px] block truncate">{c}</span>
          <input type="number" min="0" step="1" value={d.b[c]} placeholder="No budget" onChange={(e) => setD({ ...d, b: { ...d.b, [c]: e.target.value } })}
            data-testid={`spend-budget-${c.replace(/\W+/g, "-").toLowerCase()}`} className={`${field} !py-1 w-full font-mono`} /></label>))}</div>
      <button type="button" onClick={save} disabled={busy} data-testid="spend-budgets-save" className={btnGold}>{busy ? "Saving…" : "Save budgets"}</button>
    </div>
  );
}

function Snapshot({ s }) {
  const top = s.categories.slice(0, 6);
  return (
    <div className="space-y-3" data-testid="spend-snapshot">
      <div className="grid grid-cols-3 gap-2">{[["Money in", s.money_in, "text-emerald-300", "in"], ["Money out", s.money_out, "text-red-300", "out"], ["Net", s.net, s.net >= 0 ? "text-nex-gold" : "text-red-300", "net"]].map(([l, v, c, k]) => (
        <div key={k} className="border border-white/10 rounded-sm p-3"><div className="nds-label-dim text-[9px]">{l}</div><div className={`font-mono text-lg ${c}`} data-testid={`spend-${k}`}>{money(v)}</div></div>))}</div>
      <div className="text-xs space-y-1">{top.map((c) => (
        <div key={c.category} className="flex items-center gap-2"><span className="flex-1 text-nex-silver truncate">{c.category}</span><span className="font-mono text-nex-chrome">{money(c.spent)}</span>
          <span className={`font-mono text-[10px] w-28 text-right ${c.over > 0 ? "text-red-300" : "text-nex-muted"}`}>{c.budget == null ? "no budget" : c.over > 0 ? `over ${money(c.over)}` : `under ${money(-c.over)}`}</span></div>))}</div>
    </div>
  );
}

/** Spending Report: itemized money in / out for Bank ...1403, Petty Cash and the Ministry Card, by week, month or year. */
export function SpendReport({ start }) {
  const [kind, setKind] = useState("month");
  const [anchor, setAnchor] = useState(start || iso(new Date()));
  const [[cf, ct], setCustom] = useState(rangeFor("month", start || iso(new Date())));
  const [ai, setAi] = useState(true);
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const [showBudgets, setShowBudgets] = useState(false);
  const [from, to] = kind === "custom" ? [cf, ct] : rangeFor(kind, anchor);
  const load = () => finApi.get("/spend-report/data", { date_from: from, date_to: to }).then((r) => setS(r.summary)).catch((e) => toast.error(finErr(e)));
  useEffect(() => { if (from <= to) load(); }, [from, to]); // eslint-disable-line
  const pdf = () => {
    setBusy(true);
    finApi.download("/spend-report/pdf", { date_from: from, date_to: to, ai }, `TEA_Spending_Report_${from}_to_${to}.pdf`).catch((e) => toast.error(finErr(e))).finally(() => setBusy(false));
  };
  return (
    <div className="space-y-4" data-testid="spend-report">
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex gap-1">{PERIODS.map(([k, l]) => (
          <button key={k} type="button" onClick={() => setKind(k)} data-testid={`spend-period-${k}`}
            className={`px-3 py-1.5 rounded-sm border text-xs ${kind === k ? "border-nex-gold bg-nex-gold/10 text-nex-gold" : "border-white/10 text-nex-silver hover:border-white/30"}`}>{l}</button>))}</div>
        {kind !== "custom" ? <label className="space-y-1"><span className="nds-label-dim text-[9px] block">Any day in the {kind}</span>
          <input type="date" value={anchor} onChange={(e) => setAnchor(e.target.value)} data-testid="spend-anchor" className={`${field} !py-1`} /></label>
          : <>{[["From", cf, (v) => setCustom([v, ct]), "spend-from"], ["To", ct, (v) => setCustom([cf, v]), "spend-to"]].map(([l, v, f, t]) => (
            <label key={t} className="space-y-1"><span className="nds-label-dim text-[9px] block">{l}</span><input type="date" value={v} onChange={(e) => f(e.target.value)} data-testid={t} className={`${field} !py-1`} /></label>))}</>}
        <span className="text-[11px] text-nex-muted pb-2" data-testid="spend-range">{from} → {to}</span>
      </div>
      {s ? <Snapshot s={s} /> : <Loader2 className="h-4 w-4 animate-spin text-nex-gold" />}
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-xs text-nex-silver"><input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} data-testid="spend-ai" />
          <Sparkles className="h-3 w-3 text-nex-gold" /> Include AI analysis (where to cut back, gaps)</label>
        <button type="button" onClick={pdf} disabled={busy || from > to} data-testid="spend-pdf" className={`${btnGold} inline-flex items-center gap-1.5`}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <FileDown className="h-3 w-3" />} {busy ? (ai ? "Writing analysis…" : "Building…") : "Download PDF"}</button>
        <button type="button" onClick={() => setShowBudgets((v) => !v)} data-testid="spend-budgets-toggle" className={`${btnGold} inline-flex items-center gap-1.5`}><PiggyBank className="h-3 w-3" /> Monthly budgets</button>
      </div>
      {showBudgets && <Budgets onSaved={load} />}
      <p className="text-[11px] text-nex-muted">The PDF has the summary, the analysis, spending by category against budget, money in by source, top payees, spending by person, who entered it, and then every item.</p>
    </div>
  );
}
