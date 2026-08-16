import React, { useEffect, useState } from "react";
import { apiClient, formatApiError, useAuth } from "@/lib/auth";
import FinanceLayout, { fmtUsd } from "./FinanceLayout";
import { Loader2, Plus, PieChart, DollarSign } from "lucide-react";
import { toast } from "sonner";

const DistributionsPage = () => {
  const { user } = useAuth();
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  // record paid form
  const [selectedPartner, setSelectedPartner] = useState("");
  const [payAmount, setPayAmount] = useState("");
  const [payDate, setPayDate] = useState(new Date().toISOString().slice(0, 10));
  const [note, setNote] = useState("");

  const load = async () => {
    try {
      const { data } = await apiClient.get("/finance/distributions/summary");
      setSummary(data);
      if (data.partners?.[0]) setSelectedPartner(data.partners[0].email);
    } catch (err) { toast.error(formatApiError(err)); }
    finally { setLoading(false); }
  };

  useEffect(() => { load(); }, []);

  const recordPaid = async (e) => {
    e.preventDefault();
    if (!user?.is_partner) return toast.error("Only Partners can record distributions");
    if (!payAmount || !selectedPartner) return toast.error("Partner and amount required");
    setBusy(true);
    try {
      await apiClient.post("/finance/distributions/paid", {
        partner_email: selectedPartner,
        amount: Number(payAmount),
        paid_at: payDate,
        note,
      });
      toast.success("Distribution recorded");
      setPayAmount(""); setNote("");
      await load();
    } catch (err) { toast.error(formatApiError(err)); }
    finally { setBusy(false); }
  };

  return (
    <FinanceLayout>
      <div className="mb-6">
        <div className="flex items-center gap-3 mb-2">
          <PieChart size={20} className="text-nex-gold" />
          <div className="mono-label">// PARTNER SPLITS</div>
        </div>
        <h1 className="serif-head text-3xl">Distributions</h1>
        <p className="text-nex-chrome mt-2 text-sm">
          Revenue − 20% COGS − 10% Reserve − Approved Expenses = Net Distributable · 50/50 split
        </p>
      </div>

      {loading ? (
        <div className="text-center py-20"><Loader2 className="animate-spin text-nex-gold mx-auto" /></div>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-8" data-testid="dist-summary">
            <Metric label="Revenue"            value={fmtUsd(summary.revenue)} />
            <Metric label="COGS (20%)"         value={fmtUsd(summary.cogs)} muted />
            <Metric label="Reserve (10%)"      value={fmtUsd(summary.reserve)} muted />
            <Metric label="Op Expenses"        value={fmtUsd(summary.expenses)} muted />
            <Metric label="Net Distributable"  value={fmtUsd(summary.net_distributable)} accent="gold" />
          </div>

          <div className="card-industrial corner-tick overflow-hidden mb-8" data-testid="partners-table">
            <div className="p-5 border-b border-nex-border">
              <div className="mono-label mb-1">// PER-PARTNER SHARE</div>
              <h2 className="serif-head text-xl">{summary.year} · {fmtUsd(summary.per_partner_share)} each</h2>
            </div>
            <table className="w-full text-sm">
              <thead className="bg-black/30 border-b border-nex-border">
                <tr className="mono-body text-[10px] uppercase tracking-[0.15em] text-nex-chrome">
                  <th className="text-left px-4 py-3">Partner</th>
                  <th className="text-right px-4 py-3">Share</th>
                  <th className="text-right px-4 py-3">Paid YTD</th>
                  <th className="text-right px-4 py-3">Remaining</th>
                </tr>
              </thead>
              <tbody>
                {summary.partners.map((p) => (
                  <tr key={p.email} className="border-b border-nex-border/50" data-testid={`partner-row-${p.email}`}>
                    <td className="px-4 py-3">
                      <div className="text-nex-silver">{p.name}</div>
                      <div className="mono-body text-[10px] text-nex-muted">{p.email}</div>
                    </td>
                    <td className="px-4 py-3 text-right text-nex-silver">{fmtUsd(p.share)}</td>
                    <td className="px-4 py-3 text-right text-nex-chrome">{fmtUsd(p.paid)}</td>
                    <td className={`px-4 py-3 text-right font-medium ${p.remaining > 0 ? "text-nex-gold" : "text-emerald-300"}`}>
                      {fmtUsd(p.remaining)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Record paid — partner-only */}
          {user?.is_partner ? (
            <form onSubmit={recordPaid} className="card-industrial corner-tick p-5" data-testid="record-paid-form">
              <div className="flex items-center gap-2 mb-4">
                <DollarSign size={16} className="text-nex-gold" />
                <div className="mono-label">// RECORD DISTRIBUTION PAID</div>
              </div>
              <div className="grid md:grid-cols-5 gap-3">
                <select value={selectedPartner} onChange={(e) => setSelectedPartner(e.target.value)} className="input-industrial" data-testid="paid-partner">
                  {summary.partners.map((p) => <option key={p.email} value={p.email}>{p.name}</option>)}
                </select>
                <input type="number" step="0.01" value={payAmount} onChange={(e) => setPayAmount(e.target.value)} placeholder="Amount" className="input-industrial" data-testid="paid-amount" />
                <input type="date" value={payDate} onChange={(e) => setPayDate(e.target.value)} className="input-industrial" data-testid="paid-date" />
                <input type="text" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" className="input-industrial" data-testid="paid-note" />
                <button type="submit" disabled={busy} className="tick-btn-primary justify-center" data-testid="paid-submit">
                  {busy ? <Loader2 size={13} className="animate-spin" /> : <><Plus size={13} /> Record</>}
                </button>
              </div>
            </form>
          ) : (
            <div className="card-industrial corner-tick p-5 text-nex-chrome text-sm text-center">
              Only Partners can record distributions.
            </div>
          )}
        </>
      )}
    </FinanceLayout>
  );
};

const Metric = ({ label, value, muted, accent }) => (
  <div className="card-industrial p-4">
    <div className="mono-label !text-[9px] mb-2">{label}</div>
    <div className={`serif-head text-2xl ${accent === "gold" ? "text-nex-gold" : muted ? "text-nex-chrome" : "text-nex-silver"}`}>
      {value}
    </div>
  </div>
);

export default DistributionsPage;
