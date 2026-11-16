import React, { useCallback, useEffect, useState } from "react";
import { apiClient, formatApiError, useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { Wallet, Calculator } from "lucide-react";
import { fmtUsd } from "./FinanceLayout";
import { MinistryCard } from "./MinistryCard";
import { BatchForm, BatchLine } from "./RegisterBatch";
import { BANK_CARD, canEditCard } from "@/lib/placement";

const OPERATING = "acct-tea-first-reliance-1403";
const PETTY = "acct-petty-cash-clearing";
const KIND = { loc_repayment: "Line of Credit repayment", check_deposit: "Self-pay check deposit", payroll_float: "Payday float", employer_payment: "Employer invoice payment", landlord_escrow: "Landlord escrow", bill_payment: "Bill payment",
  pmc_payout: "PMC payout", closeout_funding: "Close-out funding", petty_replenish: "Petty Cash replenish", cash_back: "Resident cash-back", imprest_open: "Imprest float opened", opening_deposit: "Opening deposit", manual_deposit: "Deposit" };

const SplitSample = ({ gross }) => {
  const [s, setS] = useState(null);
  useEffect(() => { apiClient.get("/fin/cash/split-preview", { params: { gross } }).then((r) => setS(r.data)).catch(() => {}); }, [gross]);
  if (!s) return null;
  return (
    <div className="border border-nex-border/60 p-3" data-testid={`split-sample-${gross}`}>
      <div className="flex justify-between items-baseline"><span className="serif-head text-xl">{fmtUsd(s.gross)}</span>
        <span className={`mono-label text-[10px] ${s.rule === "safety_floor" ? "text-amber-300" : "text-emerald-400"}`}>{s.rule === "safety_floor" ? "Safety floor · 35 / 35 / 30" : "Standard · $175 / $125"}</span></div>
      <div className="text-xs mt-2 space-y-1">
        <div className="flex justify-between"><span>Rent Escrow</span><span>{fmtUsd(s.rent)}</span></div>
        <div className="flex justify-between"><span>PACT Fee</span><span>{fmtUsd(s.case_management)}</span></div>
        <div className="flex justify-between font-semibold"><span>Resident take-home</span><span>{fmtUsd(s.net)}</span></div>
      </div>
    </div>
  );
};

const FIXED = ["opening_balance", "imprest_open"];
const FIXED_OPEN = ["opening_balance", "opening_deposit", "imprest_open"];
const SOURCE = (k) => (["check_deposit", "cash_back", "cash_receipt", "payroll_float"].some((p) => k.startsWith(p)) ? "the paycheck goes back to waiting for approval and its ledger entries are reversed"
  : k.startsWith("bill_payment") ? "the bill is marked unpaid" : k.startsWith("employer_payment") ? "the invoice payment is reversed" : k.startsWith("manual_tx") ? "the transaction is removed"
  : k.startsWith("landlord_escrow") ? "the landlord payment is voided" : "nothing else is linked to it");

const TagResident = ({ x, people, onSaved }) => {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const save = async (ids) => {
    try { await apiClient.post(`/fin/cash/register/${x.id}/residents`, { resident_ids: ids }); setOpen(false); setQ(""); onSaved(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const cur = (x.residents || []).map((r) => r.id);
  if (!open) return <button type="button" onClick={() => setOpen(true)} data-testid={`register-tag-resident-${x.id}`} className="block text-[10px] font-mono uppercase text-nex-muted hover:text-sky-200">{cur.length ? "Change resident" : "+ Tag resident"}</button>;
  const hits = q.trim() ? people.filter((p) => p.name.toLowerCase().includes(q.trim().toLowerCase())).slice(0, 6) : [];
  return (
    <span className="block mt-1 space-y-1" data-testid={`register-tag-box-${x.id}`}>
      <span className="flex gap-1">
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find resident…" data-testid={`register-tag-search-${x.id}`} className="bg-transparent border border-nex-border/60 px-1.5 py-0.5 text-[11px] w-40" />
        {cur.length > 0 && <button type="button" onClick={() => save([])} data-testid={`register-tag-clear-${x.id}`} className="text-[10px] font-mono uppercase text-red-300">Clear</button>}
        <button type="button" onClick={() => setOpen(false)} className="text-[10px] font-mono uppercase text-nex-muted">Cancel</button>
      </span>
      {hits.map((p) => <button key={p.id} type="button" onClick={() => save([...cur.filter((c) => c !== p.id), p.id])} data-testid={`register-tag-pick-${x.id}-${p.id}`} className="block text-left text-[11px] text-sky-200 hover:underline">{p.name}{p.status !== "active" ? ` · ${p.status}` : ""}</button>)}
    </span>
  );
};

const Row = ({ x, onUndo, onRemove, people, onTagged, onClear, pick }) => (
  <div className="flex justify-between gap-3 px-3 py-2 border-b border-nex-border/30 text-xs">
    {pick && <input type="checkbox" checked={pick.on} disabled={!pick.ok} onChange={pick.toggle} data-testid={`register-batch-pick-${x.id}`} className="h-4 w-4 mt-0.5 accent-amber-400 shrink-0" title={pick.ok ? "Add to the check" : "Only money-out lines not already in a batch"} />}
    <span className="flex-1 min-w-0"><span className="text-nex-muted">{x.date}</span> · {KIND[x.kind] || x.kind.replace(/_/g, " ")}<span className="text-nex-muted block">{x.memo}</span>{x.residents?.length > 0 && <span data-testid={`register-resident-${x.id}`} className="block text-sky-200">Resident · {x.residents.length > 3 ? `${x.residents.slice(0, 3).map((r) => r.name).join(", ")} +${x.residents.length - 3} more` : x.residents.map((r) => r.name).join(", ")}</span>}
      {onRemove && people && !FIXED.includes(x.kind) && <TagResident x={x} people={people} onSaved={onTagged} />}</span>
    <span className="flex items-start gap-2 shrink-0">
      {onRemove && !FIXED.includes(x.kind) && !x.batch_id && <button type="button" onClick={() => onRemove(x)} data-testid={`register-remove-correction-${x.id}`}
        className="px-2 py-0.5 text-[10px] font-mono uppercase border border-amber-400/40 text-amber-200 hover:bg-amber-500/10 transition-colors rounded-sm">Remove — Correction</button>}
      {onUndo && x.kind === "petty_replenish" && x.amount > 0 && <button type="button" onClick={() => onUndo(x)} data-testid={`petty-undo-replenish-${x.ref}`}
        className="px-2 py-0.5 text-[10px] font-mono uppercase border border-red-400/40 text-red-300 hover:bg-red-500/10 transition-colors rounded-sm">Undo replenish</button>}
      <span className={`tabular-nums ${x.amount < 0 ? "text-red-300" : "text-emerald-300"}`}>{fmtUsd(x.amount)}<span className="text-nex-muted block text-right">{fmtUsd(x.balance_after)}</span></span>
      <label className={`flex flex-col items-center gap-0.5 ${onClear && !FIXED_OPEN.includes(x.kind) ? "cursor-pointer" : "opacity-60"}`} title={x.cleared ? `Cleared${x.cleared_by ? ` · ${x.cleared_by}` : ""}${x.cleared_at ? ` · ${x.cleared_at.slice(0, 10)}` : ""}` : "Not cleared yet"}>
        <input type="checkbox" checked={!!x.cleared} disabled={!onClear || FIXED_OPEN.includes(x.kind)} onChange={(e) => onClear(x, e.target.checked)}
          data-testid={`register-cleared-${x.id}`} className="h-4 w-4 accent-emerald-400 cursor-pointer" />
        <span className={`text-[8px] font-mono uppercase ${x.cleared ? "text-emerald-300" : "text-nex-muted"}`}>{x.cleared ? "Cleared" : "Clear"}</span>
      </label>
    </span>
  </div>
);

const NOT_BILL = ["petty_replenish", "imprest_open", "cash_back", "payroll_float", "closeout_funding", "opening_balance", "opening_deposit"];
const Register = ({ title, data, testid, onUndo, onRemove, people, onTagged, onClear, batching, onBatched }) => {
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState([]);
  const [open, setOpen] = useState({});
  const rows = data?.rows || [];
  const batches = Object.fromEntries((data?.batches || []).map((b) => [b.id, b]));
  const seen = new Set();
  const items = [];
  rows.forEach((x) => {
    const b = x.batch_id && batches[x.batch_id];
    if (!b) { items.push({ x }); return; }
    if (seen.has(b.id)) return;
    seen.add(b.id); items.push({ b, rows: rows.filter((y) => y.batch_id === b.id) });
  });
  const total = rows.filter((x) => picked.includes(x.id)).reduce((a, x) => a + x.amount, 0);
  const rp = { onUndo, onRemove, people, onTagged, onClear };
  const pick = (x) => picking && { on: picked.includes(x.id), ok: (picking === "deposit" ? x.amount > 0 : x.amount < 0) && !x.batch_id && !NOT_BILL.includes(x.kind), toggle: () => setPicked((p) => (p.includes(x.id) ? p.filter((i) => i !== x.id) : [...p, x.id])) };
  const undoBatch = async (b) => {
    if (!window.confirm(`Undo the ${b.kind === "deposit" ? "deposit" : "reimbursement check"} "${b.memo}"? Its ${b.count} lines go back to separate lines. Nothing else changes.`)) return;
    try { await apiClient.delete(`/fin/cash/batches/${b.id}`); toast.success("Batch undone"); onBatched(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const clearBatch = async (b, on) => {
    try { await apiClient.post(`/fin/cash/batches/${b.id}/cleared`, { cleared: on }); onBatched(); } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div data-testid={testid}>
      <div className="flex justify-between items-baseline mb-1">
        <span className="mono-label">{title}{data?.account?.opening_balance?.locked && <span className="text-emerald-400 normal-case tracking-normal ml-2" data-testid={`${testid}-opening-locked`}>· opening {fmtUsd(data.account.opening_balance.amount)} locked {data.account.opening_balance.as_of}</span>}</span>
        <span className="serif-head text-xl" data-testid={`${testid}-balance`}>{fmtUsd(data?.account?.balance || 0)}</span>
      </div>
      {data?.reconcile && <div className="flex flex-wrap justify-between gap-2 mb-1 text-[11px] font-mono" data-testid={`${testid}-reconcile`}>
        <span className="text-emerald-300">Cleared balance <span data-testid={`${testid}-cleared-balance`}>{fmtUsd(data.reconcile.cleared_balance)}</span></span>
        <span className={data.reconcile.not_cleared_count ? "text-amber-200" : "text-nex-muted"}>Not cleared <span data-testid={`${testid}-not-cleared`}>{fmtUsd(data.reconcile.not_cleared_total)}</span> · {data.reconcile.not_cleared_count} item{data.reconcile.not_cleared_count === 1 ? "" : "s"}</span>
      </div>}
      {batching && !picking && <div className="flex gap-2 mb-1">
        <button type="button" onClick={() => setPicking("check")} data-testid="register-batch-start" className="px-2 py-0.5 text-[10px] font-mono uppercase border border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10 rounded-sm">+ Reimbursement batch</button>
        <button type="button" onClick={() => setPicking("deposit")} data-testid="register-deposit-batch-start" className="px-2 py-0.5 text-[10px] font-mono uppercase border border-emerald-400/50 text-emerald-300 hover:bg-emerald-500/10 rounded-sm">+ Deposit batch</button></div>}
      {picking && <BatchForm key={picking} kind={picking} accountId={data.account?.id} picked={picked} total={total} onCancel={() => { setPicking(false); setPicked([]); }} onDone={() => { setPicking(false); setPicked([]); onBatched(); }} />}
      <div className={`${picking ? "max-h-96" : "max-h-56"} overflow-y-auto border border-nex-border/40`}>
        {rows.length === 0 && <div className="p-3 text-xs text-nex-muted">No postings yet. Automatic postings start Nov 1, 2026.</div>}
        {items.map((it) => (it.b
          ? <BatchLine key={it.b.id} b={it.b} rows={it.rows} open={!!open[it.b.id]} toggle={() => setOpen((o) => ({ ...o, [it.b.id]: !o[it.b.id] }))} onClear={onClear ? clearBatch : null} onUndo={batching ? undoBatch : null}>
              {it.rows.map((x) => <Row key={x.id} x={x} {...rp} />)}</BatchLine>
          : <Row key={it.x.id} x={it.x} {...rp} pick={pick(it.x)} />))}
      </div>
    </div>
  );
};

export const CashLedgerCard = ({ onChange }) => {
  const { user } = useAuth();
  const [op, setOp] = useState(null);
  const [petty, setPetty] = useState(null);
  const [cz, setCz] = useState(null);
  const [held, setHeld] = useState(null);
  const [busy, setBusy] = useState(false);
  const sa = canEditCard(user, BANK_CARD);
  const load = useCallback(() => {
    apiClient.get("/fin/cash/register", { params: { account_id: OPERATING } }).then((r) => setOp(r.data)).catch(() => {});
    apiClient.get("/fin/cash/register", { params: { account_id: PETTY } }).then((r) => setPetty(r.data)).catch(() => {});
    apiClient.get("/fin/cash/resident-savings").then((r) => setHeld(r.data)).catch(() => {});
    apiClient.get("/finance/bank-accounts").then((r) => {
      const c = (r.data.items || []).find((a) => a.retained_for);
      if (c) apiClient.get("/fin/cash/register", { params: { account_id: c.id } }).then((x) => setCz(x.data));
    }).catch(() => {});
  }, []);
  useEffect(() => { if (sa) load(); }, [sa, load]);
  useEffect(() => {  // savings change as paychecks and withdrawals post: keep the liability line current
    if (!sa) return undefined;
    const t = setInterval(() => apiClient.get("/fin/cash/resident-savings").then((r) => setHeld(r.data)).catch(() => {}), 60000);
    return () => clearInterval(t);
  }, [sa]);
  const [people, setPeople] = useState(null);
  const saOnly = user?.role === "super_admin" && !user?.preview_by && !user?.login_as_by;
  useEffect(() => { if (saOnly) apiClient.get("/fin/cash/residents-list").then((r) => setPeople(r.data.residents)).catch(() => {}); }, [saOnly]);
  if (!sa || !op || !petty) return null;

  const act = async (path, msg, body = {}) => {
    setBusy(true);
    try { const r = await apiClient.post(path, body); toast.success(msg(r.data)); load(); onChange?.(); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const undo = (x) => {
    if (!window.confirm(`Undo the ${fmtUsd(x.amount)} replenishment from ${x.date}? It comes off the drawer, goes back to ...1403, and is logged as undone by you.`)) return;
    act(`/fin/cash/petty/replenish/${x.ref}/undo`, (d) => `Replenishment undone · ${fmtUsd(d.amount)} back to ...1403`);
  };
  const isSa = user?.role === "super_admin" && !user?.preview_by && !user?.login_as_by;
  const remove = (x) => {
    const reason = window.prompt(`Remove this ${fmtUsd(x.amount)} entry from ${x.date}?\n\n${x.memo}\n\nIt comes off the register (with its reversal and any matching line on the other account), the balance moves back, and ${SOURCE(x.kind)}. Logged as done by you.\n\nWhy are you removing it?`);
    if (reason === null) return;
    if (reason.trim().length < 3) { toast.error("Write a short reason"); return; }
    act(`/fin/cash/register/${x.id}/remove-correction`, (d) => `Removed ${d.removed} line${d.removed === 1 ? "" : "s"} · ${d.undone}`, { reason });
  };
  const short = petty?.account ? Math.max((petty.account.imprest || 2000) - petty.account.balance, 0) : 0;
  const canClear = !user?.preview_by;
  const clear = async (x, on) => {
    try { await apiClient.post(`/fin/cash/register/${x.id}/cleared`, { cleared: on }); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const ck = canClear ? clear : null;

  return (
    <div className="card-industrial p-5 mb-6" data-testid="cash-ledger-card">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2 font-semibold"><Wallet size={16} className="text-nex-gold" /> Cash ledger · TEA-First Reliance ...1403 & Petty Cash</div>
        {petty?.account
          ? <button type="button" disabled={busy || short < 0.005} onClick={() => act("/fin/cash/petty/replenish", (d) => `Petty Cash replenished · ${fmtUsd(d.amount)}`)} className="tick-btn-primary text-xs !py-2 !px-3" data-testid="petty-replenish-btn">
              {short < 0.005 ? "Drawer at $2,000 float" : `Replenish drawer · ${fmtUsd(short)}`}</button>
          : <button type="button" disabled={busy} onClick={() => act("/fin/cash/petty/open", () => "Petty Cash Clearing opened at $2,000.00")} className="tick-btn-primary text-xs !py-2 !px-3" data-testid="petty-open-btn">Open Petty Cash ($2,000 float)</button>}
      </div>
      <div className="mb-4 text-sm" data-testid="cash-total">Starting cash across active accounts: <span className="font-semibold">{fmtUsd((op.account?.balance || 0) + (petty.account?.balance || 0) + (cz?.account?.balance || 0))}</span></div>
      {held && (
        <div className="mb-4 border border-amber-400/40 bg-amber-400/[0.06] px-3 py-2 text-sm flex flex-wrap items-center justify-between gap-2" data-testid="resident-savings-held">
          <div><span className="font-semibold">Resident Savings Held</span> <span className="mono-label text-[10px] text-amber-300 ml-1">LIABILITY</span>
            <div className="text-xs text-nex-muted">Held in TEA-First Reliance ...1403 — set at {fmtUsd(held.baseline)} on {String(held.baseline_as_of || "").slice(0, 10)}{held.change_since ? `, ${held.change_since > 0 ? "+" : "−"}${fmtUsd(Math.abs(held.change_since))} savings activity since` : ""}. Belongs to the residents, not TEA.</div></div>
          <div className="text-right"><span className="serif-head text-xl text-amber-200" data-testid="resident-savings-held-total">{fmtUsd(held.total)}</span>
            <div className="text-xs text-nex-muted" data-testid="resident-savings-held-net">Usable ...1403 balance: <span className="text-white font-semibold">{fmtUsd((op.account?.balance || 0) - held.total)}</span></div></div>
        </div>
      )}
      <div className="grid lg:grid-cols-3 gap-5">
        <Register onRemove={isSa ? remove : null} people={people} onTagged={load} title="TEA-First Reliance ...1403 · operating" data={op} testid="register-operating" onClear={ck} batching={isSa} onBatched={load} />
        {cz && <Register title={`${cz.account.nickname} ...${cz.account.last4} · ${cz.account.legal_name || "legacy"}`} data={cz} testid="register-citizens" onRemove={isSa ? remove : null} people={people} onTagged={load} onClear={ck} />}
        <Register title="Petty Cash Clearing · drawer" data={petty} testid="register-petty" onUndo={isSa ? undo : null} onRemove={isSa ? remove : null} people={people} onTagged={load} onClear={ck} />
      </div>
      <MinistryCard onChange={load} />
      <div className="mt-5">
        <div className="mono-label mb-2 flex items-center gap-2"><Calculator size={13} /> Paycheck split · Prorated Safety Floor (under $428.57 → 35% Rent · 35% PACT Fee · 30% resident)</div>
        <div className="grid grid-cols-2 gap-3"><SplitSample gross={350} /><SplitSample gross={600} /></div>
      </div>
    </div>
  );
};
