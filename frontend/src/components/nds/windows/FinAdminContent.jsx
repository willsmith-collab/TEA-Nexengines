import React, { useCallback, useEffect, useState } from "react";
import { FileDown, HandCoins, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { finApi, finErr, money } from "@/lib/financeApi";
import FinAdminCashDue from "@/components/nds/windows/FinAdminCashDue";
import { btnGold, btnRed, field } from "@/components/nds/windows/finance/parts";

const lbl = (s) => new Date(`${s}T12:00:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" });

const Tile = ({ k, v, sub, tone = "text-nex-silver", tid }) => (
  <div className="border border-white/10 rounded-sm p-3 bg-black/20" data-testid={tid}>
    <div className="font-mono text-[9px] tracking-[0.18em] uppercase text-nex-muted">{k}</div>
    <div className={`text-xl font-mono mt-1 ${tone}`}>{v}</div>
    {sub && <div className="text-[11px] text-nex-muted mt-0.5">{sub}</div>}
  </div>
);

function People({ title, rows, tone, tid, unpaid, waiting }) {
  return (
    <div className="border border-white/10 rounded-sm" data-testid={tid}>
      <div className={`px-3 py-2 font-mono text-[10px] tracking-[0.18em] uppercase border-b border-white/10 ${tone}`}>{title} · {rows.length}</div>
      {!rows.length ? <p className="px-3 py-3 text-xs text-nex-muted">Nobody</p> : (
        <ul className="divide-y divide-white/5 max-h-[300px] overflow-y-auto">
          {rows.map((x) => (
            <li key={x.resident_id} className="px-3 py-2 flex items-center gap-3 text-xs" data-testid={`${tid}-${x.resident_id}`}>
              <span className="flex-1 min-w-[96px] truncate text-nex-silver">{x.name}</span>
              {unpaid ? <span className="font-mono text-red-300">owes {money(125)} · she misses {money(15)}</span> : waiting ? <span className="font-mono text-amber-200">PACT {money(x.pending)} waiting · earns {money(x.would_earn)} once paid</span> : <>
                <span className="font-mono text-nex-muted min-w-0 text-right">PACT {money(x.pact)}{x.pact < 125 ? ` of ${money(125)}` : ""}{x.pending > 0 ? ` · ${money(x.pending)} more waiting` : ""}</span>
                <span className="font-mono text-emerald-300 w-16 text-right">{money(x.earns)}</span>
              </>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Payout({ w, canPay, onDone }) {
  const [acct, setAcct] = useState("bank");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async (path, body, ok) => { setBusy(true); try { await finApi.post(path, body); toast.success(ok); setNote(""); onDone(); } catch (e) { toast.error(finErr(e)); } setBusy(false); };
  const p = w.payout;
  if (p) return (
    <div className="flex flex-wrap items-center gap-2 text-xs border border-emerald-400/30 bg-emerald-500/[0.05] rounded-sm p-3" data-testid="fin-admin-paid">
      <span className="text-emerald-200">Paid {money(p.amount)} from {p.account === "petty" ? "Petty Cash" : "Bank ...1403"} · {p.paid_by?.name} · {new Date(p.paid_at).toLocaleDateString()}</span>
      {canPay && <>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why undo (required)" data-testid="fin-admin-unpay-note" className={`${field} py-1 text-xs flex-1 min-w-[140px]`} />
        <button type="button" disabled={busy || note.replace(/[^A-Za-z]/g, "").length < 5} onClick={() => go("/fin-admin/unpay", { week: w.week, note }, "Payment undone")} data-testid="fin-admin-unpay" className={btnRed}>Undo payment</button>
      </>}
    </div>
  );
  if (!canPay) return <p className="text-xs text-nex-muted" data-testid="fin-admin-unpaid-note">Not paid out yet for this week.</p>;
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs border border-nex-gold/30 rounded-sm p-3" data-testid="fin-admin-pay-box">
      <span className="text-nex-silver">Pay {money(w.earned)} for this week from</span>
      <select value={acct} onChange={(e) => setAcct(e.target.value)} data-testid="fin-admin-pay-account" className={`${field} py-1 text-xs`}>
        <option value="bank">Bank ...1403</option><option value="petty">Petty Cash</option>
      </select>
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" data-testid="fin-admin-pay-note" className={`${field} py-1 text-xs flex-1 min-w-[140px]`} />
      <button type="button" disabled={busy || w.earned <= 0} onClick={() => go("/fin-admin/pay", { week: w.week, account: acct, note }, `Paid ${money(w.earned)}`)} data-testid="fin-admin-pay" className={btnGold}>{busy ? "Paying…" : "Record payment"}</button>
    </div>
  );
}

function Statement() {
  const months = [...Array(6)].map((_, i) => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - i); return d.toISOString().slice(0, 7); });
  const [m, setM] = useState(months[0]);
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await finApi.download("/fin-admin/statement.pdf", { month: m }, `financial-admin-pay-${m}.pdf`); } catch (e) { toast.error(finErr(e)); } setBusy(false); };
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="fin-admin-statement">
      <span className="text-nex-muted">Monthly pay statement</span>
      <select value={m} onChange={(e) => setM(e.target.value)} data-testid="fin-admin-statement-month" className={`${field} py-1 text-xs`}>
        {months.map((x) => <option key={x} value={x}>{new Date(`${x}-15T12:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" })}</option>)}
      </select>
      <button type="button" disabled={busy} onClick={go} data-testid="fin-admin-statement-download" className={`${btnGold} inline-flex items-center gap-1`}><FileDown className="h-3 w-3" />{busy ? "Building…" : "Download PDF"}</button>
    </div>
  );
}

/** Financial Admin: PACT Fees collected each Friday, who still owes, and her $15-per-resident pay (pro-rated on part payments). */
export default function FinAdminContent() {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [wk, setWk] = useState("");
  const load = useCallback(() => finApi.get("/fin-admin").then((x) => { setD(x); setErr(null); setWk((c) => c || x.weeks[0]?.week || ""); }).catch((e) => setErr(finErr(e))), []);
  useEffect(() => { load(); }, [load]);
  if (err) return <p className="p-6 text-sm text-red-300" data-testid="fin-admin-error">{err}</p>;
  if (!d) return <p className="p-6 text-sm text-nex-muted">Loading…</p>;
  const w = d.weeks.find((x) => x.week === wk) || d.weeks[0];
  return (
    <div className="p-5 space-y-5" data-testid="fin-admin">
      <div className="flex flex-wrap items-center gap-3">
        <HandCoins className="h-5 w-5 text-nex-gold" />
        <p className="text-xs text-nex-muted flex-1 min-w-[240px]">{money(d.rate)} for every resident who pays their PACT Fee that Friday. Part payments earn their share ($80 of $125 = 64% = $9.60). Only the PACT Fee actually collected counts — Cash in Hand, Rent and LOC never earn — in the week it came in (Saturday through Friday midnight, from Nov 6 on). A 2-week check that was split brings both PACT Fees that week. PACT waiting on an employer invoice earns once the invoice is paid.</p>
        <select value={w.week} onChange={(e) => setWk(e.target.value)} data-testid="fin-admin-week" className={`${field} py-1 text-xs`}>
          {d.weeks.map((x) => <option key={x.week} value={x.week}>Week ending {lbl(x.week)}{x.payout ? " · paid" : ""}</option>)}
        </select>
        <button type="button" onClick={load} data-testid="fin-admin-refresh" className="text-nex-muted hover:text-white"><RefreshCw className="h-4 w-4" /></button>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <Tile k="She earned" v={money(w.earned)} tone="text-emerald-300" sub={`${w.full} paid in full · ${w.partial} part`} tid="fin-admin-earned" />
        <Tile k="If everyone pays" v={money(w.potential)} sub={`${w.due} residents due × ${money(d.rate)}`} tid="fin-admin-potential" />
        <Tile k="Waiting on employer" v={money(w.waiting_amount || 0)} tone="text-amber-200" sub={`${(w.waiting || []).length} residents · earns once paid`} tid="fin-admin-waiting" />
        <Tile k="Total admin waiting" v={money(d.total_waiting?.amount || 0)} tone="text-amber-300" sub={`all weeks · ${d.total_waiting?.residents || 0} residents · ${money(d.total_waiting?.pact || 0)} PACT on unpaid employer invoices`} tid="fin-admin-total-waiting" />
        <Tile k="Missed" v={money(w.missed)} tone={w.missed > 0 ? "text-red-300" : "text-nex-silver"} sub={`${w.unpaid.length} didn't pay`} tid="fin-admin-missed" />
        <Tile k="Paid out" v={w.payout ? money(w.payout.amount) : "—"} tone={w.payout ? "text-emerald-300" : "text-nex-muted"} sub={w.payout ? (w.payout.account === "petty" ? "Petty Cash" : "Bank") : "not yet"} tid="fin-admin-paidout" />
      </div>
      <Payout w={w} canPay={d.can_pay} onDone={load} />
      <Statement />
      {d.can_hand_out && <FinAdminCashDue />}
      <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-4">
        <People title="Paid PACT this Friday" rows={w.paid} tone="text-emerald-200" tid="fin-admin-paid-list" />
        <People title="Waiting on employer" rows={w.waiting || []} tone="text-amber-200" tid="fin-admin-waiting-list" waiting />
        <People title="Should have paid · didn't" rows={w.unpaid} tone="text-red-200" tid="fin-admin-unpaid-list" unpaid />
        <People title="Total admin waiting · all weeks" rows={d.total_waiting?.people || []} tone="text-amber-300" tid="fin-admin-total-waiting-list" waiting />
      </div>
      <div className="border border-white/10 rounded-sm overflow-x-auto" data-testid="fin-admin-history">
        <table className="w-full text-xs">
          <thead className="font-mono text-[9px] tracking-[0.14em] uppercase text-nex-muted"><tr>
            <th className="text-left p-2">Friday</th><th className="text-right p-2">Paid</th><th className="text-right p-2">Due</th><th className="text-right p-2">Earned</th><th className="text-right p-2">If all paid</th><th className="text-right p-2">Paid out</th></tr></thead>
          <tbody>{d.weeks.map((x) => (
            <tr key={x.week} onClick={() => setWk(x.week)} className={`border-t border-white/5 cursor-pointer hover:bg-nex-gold/5 ${x.week === w.week ? "bg-nex-gold/[0.06]" : ""}`} data-testid={`fin-admin-history-${x.week}`}>
              <td className="p-2 text-nex-silver">{lbl(x.week)}</td><td className="p-2 text-right font-mono">{x.paid.length}</td><td className="p-2 text-right font-mono">{x.due}</td>
              <td className="p-2 text-right font-mono text-emerald-300">{money(x.earned)}</td><td className="p-2 text-right font-mono">{money(x.potential)}</td>
              <td className="p-2 text-right font-mono">{x.payout ? money(x.payout.amount) : "—"}</td></tr>))}</tbody>
        </table>
      </div>
    </div>
  );
}
