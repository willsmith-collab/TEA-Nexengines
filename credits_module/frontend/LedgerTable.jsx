/**
 * LedgerTable — transaction history, visible to both client and owner.
 * Usage: <LedgerTable clientId={id} apiBase={API} limit={100} />
 */
import React, { useEffect, useState } from "react";
import axios from "axios";
import { Cog, Zap, Wrench, RotateCw } from "lucide-react";

const ICONS = {
  service_draw: <Cog size={12} className="text-nex-chrome" />,
  ai_usage: <Zap size={12} className="text-nex-gold" />,
  manual_adjust: <Wrench size={12} className="text-purple-300" />,
  refill: <RotateCw size={12} className="text-emerald-300" />,
  topup: <RotateCw size={12} className="text-emerald-300" />,
};

export default function LedgerTable({ clientId, apiBase, limit = 100 }) {
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    axios.get(`${apiBase}/api/credits/ledger/${clientId}?limit=${limit}`)
      .then((r) => setItems(r.data.items || []))
      .finally(() => setLoading(false));
  }, [clientId, apiBase, limit]);

  const filtered = filter === "all" ? items : items.filter((t) => t.type === filter);
  const TYPES = ["all", "ai_usage", "service_draw", "manual_adjust", "refill"];

  return (
    <div data-testid="credits-ledger">
      <div className="flex items-center justify-between mb-4">
        <div className="mono-label">// Transaction Ledger</div>
        <div className="flex gap-2">
          {TYPES.map((t) => (
            <button key={t} onClick={() => setFilter(t)}
              className={`mono-body text-[10px] uppercase tracking-widest px-2 py-1 border ${
                filter === t ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-chrome"
              }`}>{t.replace("_", " ")}</button>
          ))}
        </div>
      </div>
      {loading ? <div className="mono-body text-[11px] text-nex-chrome">Loading...</div> :
       filtered.length === 0 ? <div className="mono-body text-[11px] text-nex-muted">No transactions.</div> :
      <div className="border border-white/10">
        <div className="grid grid-cols-12 mono-body text-[10px] uppercase tracking-widest px-4 py-2 bg-[#0B0F19] border-b border-white/10">
          <div className="col-span-2">Time</div>
          <div className="col-span-2">Type</div>
          <div className="col-span-4">Reason</div>
          <div className="col-span-2 text-right">Amount</div>
          <div className="col-span-2">Pool</div>
        </div>
        {filtered.map((t) => (
          <div key={t.id} className="grid grid-cols-12 px-4 py-2 text-[12px] border-b border-white/5 last:border-b-0">
            <div className="col-span-2 mono-body text-nex-muted">{new Date(t.timestamp).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</div>
            <div className="col-span-2 flex items-center gap-2 mono-body text-[11px]">{ICONS[t.type]}{t.type.replace("_", " ")}</div>
            <div className="col-span-4 text-nex-silver">{t.reason}</div>
            <div className={`col-span-2 text-right font-mono ${t.amount < 0 ? "text-red-400" : "text-emerald-300"}`}>
              {t.amount < 0 ? "" : "+"}{Math.round(t.amount)}
            </div>
            <div className="col-span-2 mono-body text-[10px] uppercase text-nex-muted">{t.pool}</div>
          </div>
        ))}
      </div>}
    </div>
  );
}
