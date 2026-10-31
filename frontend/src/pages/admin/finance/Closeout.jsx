import React, { useCallback, useEffect, useState } from "react";
import { apiClient, formatApiError, useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { Lock, CalendarCheck } from "lucide-react";
import { fmtUsd } from "./FinanceLayout";

const MONTH = "2026-10";
const TONE = { operating: "text-nex-silver", restricted: "text-sky-300", receivable: "text-amber-300", scheduled: "text-nex-muted" };

const Shares = ({ c, onPay, busy }) => (
  <div className="grid grid-cols-2 lg:grid-cols-4 gap-3" data-testid="closeout-shares">
    {c.shares.map((s, i) => (
      <div key={s.name} className="border border-nex-border/60 p-3 flex flex-col" data-testid={`closeout-share-${i}`}>
        <div className="mono-label text-[10px]">{s.kind === "reserve" ? "Retained · 25%" : "PMC partner · 25%"}</div>
        <div className="text-sm mt-1">{s.name}</div>
        <div className="text-nex-muted text-[11px]">{s.kind === "reserve" ? `Stays in ${s.stays_in}` : s.organization}</div>
        <div className="serif-head text-2xl mt-2" data-testid={`closeout-share-amount-${i}`}>{fmtUsd(s.amount)}</div>
        {s.kind === "pmc" && c.locked && (s.paid?.date
          ? <div className="mono-label text-[10px] text-emerald-400 mt-2" data-testid={`closeout-share-paid-${i}`}>Paid {s.paid.date} · from ...1403</div>
          : onPay && <button type="button" disabled={busy} onClick={() => onPay(s)} className="tick-btn-primary text-[11px] !py-1.5 !px-2 mt-2 self-start" data-testid={`closeout-payout-btn-${i}`}>Record payout</button>)}
      </div>
    ))}
  </div>
);

const Ledger = ({ l }) => (
  <div className="mt-5" data-testid="closeout-opening-ledger">
    <div className="mono-label mb-2">Opening ledger · {l.as_of} · {l.account}</div>
    <table className="w-full text-sm">
      <tbody>
        {l.lines.map((x) => (
          <tr key={x.key} className={`border-b border-nex-border/40 ${x.total ? "font-semibold" : ""}`} data-testid={`ledger-line-${x.key}`}>
            <td className={`py-2 pr-3 ${TONE[x.group]}`}>{x.label}{x.note && <span className="text-nex-muted text-[11px] font-normal"> · {x.note}</span>}</td>
            <td className="py-2 text-right tabular-nums">{fmtUsd(x.amount)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

export const CloseoutCard = () => {
  const { user } = useAuth();
  const [c, setC] = useState(null);
  const [busy, setBusy] = useState(false);
  const sa = user?.role === "super_admin";
  const viewer = sa || !!user?.card_access?.cap_18;
  const load = useCallback(() => apiClient.get(`/fin/closeout/${MONTH}`).then((r) => setC(r.data)).catch(() => {}), []);
  useEffect(() => { if (viewer) load(); }, [viewer, load]);
  if (!viewer || !c) return null;

  const lock = async () => {
    setBusy(true);
    try { const r = await apiClient.post(`/fin/closeout/${MONTH}/lock`); setC(r.data); toast.success("October close-out locked"); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };

  const pay = async (s) => {
    if (!window.confirm(`Record ${fmtUsd(s.amount)} paid to ${s.name} from TEA-First Reliance ...1403?`)) return;
    setBusy(true);
    try { const r = await apiClient.post(`/fin/closeout/${MONTH}/payout/${s.partner_id}`); setC(r.data); toast.success(`${s.name} · ${fmtUsd(s.amount)} payout recorded`); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };

  return (
    <div className="card-industrial corner-tick p-5 mb-8" data-testid="closeout-card">
      <div className="flex flex-col md:flex-row md:items-start justify-between gap-3 mb-4">
        <div>
          <div className="flex items-center gap-2 font-semibold"><CalendarCheck size={16} className="text-nex-gold" /> October 2026 close-out · distribution {c.distribution_date}</div>
          <p className="text-nex-muted text-xs mt-1">Settled only. Case Management pool {fmtUsd(c.pool)} · Rent {fmtUsd(c.rent.settled)} locked to Landlord Escrow. Pending employer invoices ({fmtUsd(c.case_management.pending_receivable)} Case Management, {fmtUsd(c.rent.pending_receivable)} Rent) stay receivable for the {c.case_management.pending_rolls_to} close-out.</p>
        </div>
        {c.locked
          ? <span className="mono-label text-emerald-400 flex items-center gap-1 shrink-0" data-testid="closeout-locked"><Lock size={12} /> Locked {c.locked_at?.slice(0, 10)}</span>
          : sa && <button type="button" disabled={busy} onClick={lock} className="tick-btn-primary text-xs !py-2 !px-3 shrink-0" data-testid="closeout-lock-btn">{busy ? "Locking…" : "Lock October figures"}</button>}
      </div>
      <Shares c={c} onPay={sa ? pay : null} busy={busy} />
      <Ledger l={c.opening_ledger} />
    </div>
  );
};
