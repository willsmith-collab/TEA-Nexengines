import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Loader2, Plus, X } from "lucide-react";
import { finApi, money } from "@/lib/financeApi";
import { day } from "@/components/nds/windows/finance/flow/TxnCard";
import { BUCKETS } from "@/components/nds/windows/finance/flow/BucketPreview";

const field = "bg-black/40 border border-white/10 rounded-sm px-2 py-1.5 text-xs text-nex-silver focus:outline-none focus:border-nex-gold/60 [color-scheme:dark]";
const NAME = Object.fromEntries(BUCKETS);
const letters = (s) => (s.match(/[A-Za-z]/g) || []).length;
const r2 = (v) => Math.round(v * 100) / 100;
const INTO = { escrow: "rent", program_fee: "cm" };

/** Waterfall order (PACT Fee, then Rent), from Cash in Hand only — never from Savings or the Line of Credit. */
export const suggest = (short, cash, note) => {
  const cm = r2(Math.min(short.cm, Math.max(cash, 0)));
  const rent = r2(Math.min(short.rent, Math.max(cash - cm, 0)));
  return [cm > 0 && { from_bucket: "checking", to_bucket: "program_fee", amount: String(cm), note }, rent > 0 && { from_bucket: "checking", to_bucket: "escrow", amount: String(rent), note }].filter(Boolean);
};

/** Problems per row in plain words, checked in order with running balances; plus rows that put more into Rent / PACT Fee than the week is short. */
export const check = (rows, bal, short) => {
  const run = { ...bal }; const left = { ...short };
  return rows.map((m) => {
    const a = r2(Number(m.amount) || 0);
    const err = !(a > 0) ? "Enter an amount above $0" : m.from_bucket === m.to_bucket ? "Pick two different buckets"
      : letters(m.note || "") < 5 ? "Write a note of at least 5 letters"
        : m.from_bucket !== "loan" && a > r2(run[m.from_bucket] || 0) + 0.005 ? `${NAME[m.from_bucket]} only has ${money(Math.max(run[m.from_bucket] || 0, 0))}.` : null;
    const k = INTO[m.to_bucket];
    const over = !err && k && a > r2(left[k]) + 0.005;
    if (!err) { run[m.from_bucket] = r2((run[m.from_bucket] || 0) - a); run[m.to_bucket] = r2((run[m.to_bucket] || 0) + a); if (k) left[k] = Math.max(r2(left[k] - a), 0); }
    return { err, over };
  });
};

function Row({ m, i, c, okOver, onChange, onOver, onRemove }) {
  return (
    <div className="space-y-1 border-t border-white/5 pt-2" data-testid={`fixw-move-row-${i}`}>
      <div className="grid grid-cols-[1fr_1fr_90px_24px] gap-1.5 items-center">
        <select value={m.from_bucket} onChange={(e) => onChange({ from_bucket: e.target.value })} data-testid={`fixw-move-from-${i}`} className={field}>{BUCKETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select value={m.to_bucket} onChange={(e) => onChange({ to_bucket: e.target.value })} data-testid={`fixw-move-to-${i}`} className={field}>{BUCKETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <input inputMode="decimal" value={m.amount} onChange={(e) => onChange({ amount: e.target.value })} placeholder="0.00" data-testid={`fixw-move-amount-${i}`} className={`${field} text-right`} />
        <button type="button" onClick={onRemove} aria-label="Remove move" data-testid={`fixw-move-remove-${i}`} className="text-nex-muted hover:text-red-300"><X className="h-3.5 w-3.5" /></button>
      </div>
      <input value={m.note} onChange={(e) => onChange({ note: e.target.value })} data-testid={`fixw-move-note-${i}`} className={`${field} w-full`} />
      {c.err && <p className="text-[11px] text-red-300" data-testid={`fixw-move-error-${i}`}>{c.err}</p>}
      {c.over && <label className="flex items-center gap-1.5 text-[11px] text-yellow-300" data-testid={`fixw-move-over-${i}`}>
        <input type="checkbox" checked={okOver} onChange={(e) => onOver(e.target.checked)} data-testid={`fixw-move-over-ok-${i}`} className="accent-amber-400" />Move more than owed?</label>}
    </div>
  );
}

/** Step 2: the week's numbers after the paycheck, then editable suggested moves, posted all or nothing. */
export function FixMoves({ rid, week, onDone, onSkip }) {
  const [d, setD] = useState(null);
  const [rows, setRows] = useState([]);
  const [over, setOver] = useState({});
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const note = `Fix week ending ${day(week)}`;
  useEffect(() => {
    let live = true;
    Promise.all([finApi.get(`/flow/dues/${rid}`), finApi.get(`/residents/${rid}/balances`)]).then(([b, bal]) => {
      if (!live) return;
      const w = b.weeks_detail.find((x) => x.week_ending === week) || {};
      const short = { rent: w.week_rent_owed || 0, cm: w.week_cm_owed || 0 };
      const avail = { ...bal.balances, escrow: Math.max(bal.balances.escrow || 0, (w.rent_paid || 0) + (w.rent_pending || 0)), program_fee: Math.max(bal.balances.program_fee || 0, (w.cm_paid || 0) + (w.cm_pending || 0)) };
      setD({ w, short, bal: avail });
      setRows(suggest(short, bal.balances.checking || 0, note));
    }).catch(() => setErr("Couldn't load this week"));
    return () => { live = false; };
  }, [rid, week, note]);
  const checks = useMemo(() => (d ? check(rows, d.bal, d.short) : []), [rows, d]);
  if (err && !d) return <p className="text-red-300 text-xs" data-testid="fixw-moves-error">{err}</p>;
  if (!d) return <div className="flex items-center gap-2 text-xs text-nex-muted" data-testid="fixw-moves-loading"><Loader2 className="h-3.5 w-3.5 animate-spin" />Loading the week…</div>;
  const covered = d.short.rent <= 0.004 && d.short.cm <= 0.004;
  const blocked = !rows.length || checks.some((c, i) => c.err || (c.over && !over[i]));
  const put = (i, patch) => { setErr(null); setRows((x) => x.map((m, j) => (j === i ? { ...m, ...patch } : m))); };
  const apply = async () => {
    setBusy(true); setErr(null);
    try {
      await finApi.post(`/flow/dues/${rid}/fix/moves`, { week, moves: rows.map((m) => ({ ...m, amount: Number(m.amount) })) });
      toast.success(`${rows.length} move${rows.length === 1 ? "" : "s"} applied`); onDone();
    } catch (e) {
      const x = e?.response?.data?.detail;
      setErr(typeof x === "string" ? x : x?.message ? `${x.message}: ${(x.rows || []).map((r) => `row ${r.row} · ${r.error}`).join(" · ")}` : "Couldn't apply the moves");
    } finally { setBusy(false); }
  };
  const N = (l, v, id) => <span data-testid={`fixw-num-${id}`}>{l} <span className="font-mono text-nex-silver">{money(v || 0)}</span></span>;
  return (
    <div className="space-y-3 text-xs" data-testid="fixw-moves">
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-nex-muted">{N("Rent short", d.short.rent, "rent-short")}{N("PACT Fee short", d.short.cm, "cm-short")}{N("LOC owed", d.w.loc_owed, "loc-owed")}{N("Cash in Hand", d.bal.checking, "cash")}{N("Savings", d.bal.savings, "savings")}</div>
      {covered && !force ? <div className="space-y-2" data-testid="fixw-covered"><p className="text-emerald-300">This week is covered.</p>
        <div className="flex items-center gap-4"><button type="button" onClick={onSkip} data-testid="fixw-covered-done" className="px-3 py-1.5 border border-nex-gold/60 text-nex-gold rounded-sm">Done</button>
          <button type="button" onClick={() => { setForce(true); setRows([{ from_bucket: "checking", to_bucket: "escrow", amount: "", note }]); }} data-testid="fixw-add-anyway" className="text-nex-muted hover:text-nex-gold underline">Add a move anyway</button></div></div> : <>
        <div className="space-y-2">{rows.map((m, i) => <Row key={i} m={m} i={i} c={checks[i] || {}} okOver={!!over[i]} onChange={(p) => put(i, p)} onOver={(v) => setOver((o) => ({ ...o, [i]: v }))} onRemove={() => { setRows((x) => x.filter((_, j) => j !== i)); setOver({}); }} />)}
          {!rows.length && <p className="text-nex-muted" data-testid="fixw-no-rows">No moves yet.</p>}
          <button type="button" onClick={() => setRows((x) => [...x, { from_bucket: "checking", to_bucket: "escrow", amount: "", note }])} data-testid="fixw-add-row" className="inline-flex items-center gap-1 text-nex-gold"><Plus className="h-3.5 w-3.5" />Add another move</button></div>
        {err && <p className="text-red-300" data-testid="fixw-apply-error">{err}</p>}
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onSkip} disabled={busy} data-testid="fixw-skip" className="text-nex-muted hover:text-nex-silver disabled:opacity-40">Skip, I'm done</button>
          <button type="button" onClick={apply} disabled={busy || blocked} data-testid="fixw-apply" className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-nex-gold/60 text-nex-gold rounded-sm disabled:opacity-40">{busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}{busy ? "Saving…" : "Apply moves"}</button>
        </div></>}
    </div>
  );
}
