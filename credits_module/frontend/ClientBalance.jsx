/**
 * ClientBalance — dual-gauge widget for the client's dashboard.
 *
 * Usage:  <ClientBalance clientId={currentClient.id} apiBase={API} />
 * Requires: Tailwind + Lucide + the /api/credits/balance endpoint from credits.py
 */
import React, { useEffect, useState } from "react";
import axios from "axios";
import { Zap, Cog, RefreshCw } from "lucide-react";

const Gauge = ({ label, value, max, color, sub }) => {
  const pct = max > 0 ? Math.min((value / max) * 100, 100) : 0;
  return (
    <div className="border border-white/10 p-5 bg-[#0F172A]">
      <div className="flex items-center justify-between mb-2">
        <div className="mono-body text-[10px] uppercase tracking-widest text-nex-chrome">{label}</div>
        <div className="mono-body text-[10px] text-nex-muted">{sub}</div>
      </div>
      <div className="serif-head text-3xl text-nex-silver">
        {Math.round(value).toLocaleString()}
        <span className="text-nex-chrome text-lg"> / {Math.round(max).toLocaleString()}</span>
      </div>
      <div className="h-1.5 bg-white/5 mt-3 relative overflow-hidden">
        <div className="absolute inset-y-0 left-0 transition-all duration-500" style={{ width: `${pct}%`, background: color }} />
      </div>
    </div>
  );
};

export default function ClientBalance({ clientId, apiBase }) {
  const [b, setB] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const { data } = await axios.get(`${apiBase}/api/credits/balance/${clientId}`);
      setB(data);
    } finally { setLoading(false); }
  };

  useEffect(() => { load(); }, [clientId]);

  if (loading || !b) return <div className="mono-body text-[11px] text-nex-chrome">Loading credits...</div>;

  const nextRefill = new Date(b.billing_period_end + "T23:59:59Z");
  const daysToRefill = Math.max(0, Math.ceil((nextRefill - new Date()) / (1000 * 60 * 60 * 24)));

  return (
    <div data-testid="credits-balance-widget" className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="mono-label">// Credit Balance</div>
        <button onClick={load} className="mono-body text-[10px] text-nex-chrome hover:text-nex-gold flex items-center gap-1">
          <RefreshCw size={11} /> refresh
        </button>
      </div>

      <div className="grid md:grid-cols-2 gap-3">
        <div className="relative">
          <Cog size={14} className="absolute top-5 right-5 text-nex-chrome" />
          <Gauge label="Service Pool (daily draw)" value={b.service_pool} max={b.service_pool_monthly}
                 color="#94A3B8" sub={`~${Math.round(b.service_daily_rate)}/day`} />
        </div>
        <div className="relative">
          <Zap size={14} className="absolute top-5 right-5 text-nex-gold" />
          <Gauge label="AI Pool (rolls over)" value={b.ai_pool} max={b.ai_pool + Math.abs(b._computed?.total || 0) * 0}
                 color="#D4AF37" sub={`${b._computed?.credit_multiplier || 3}× multiplier on raw cost`} />
        </div>
      </div>

      <div className="mono-body text-[10px] text-nex-muted flex justify-between border-t border-white/5 pt-3">
        <span>Cycle: {b.billing_period_start} → {b.billing_period_end}</span>
        <span>Refill in <span className="text-nex-gold">{daysToRefill}d</span></span>
      </div>
    </div>
  );
}
