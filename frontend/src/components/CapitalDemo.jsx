import React, { useEffect, useMemo, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { LineChart, FileSignature, Receipt, TrendingUp, CircleDot, DollarSign } from "lucide-react";

const INVOICES = [
  { id: "INV-1042", client: "Kingston Group", amount: 12500, due: 3, status: "sent", stage: "Awaiting payment" },
  { id: "INV-1041", client: "Hilton Corp", amount: 8750, due: 12, status: "viewed", stage: "Viewed 2x · no pay" },
  { id: "INV-1039", client: "Lowcountry Supply", amount: 24000, due: -2, status: "overdue", stage: "Auto-reminder sent 09:03" },
  { id: "INV-1038", client: "Marina Ventures", amount: 4200, due: 0, status: "paid", stage: "Wire cleared today" },
  { id: "INV-1036", client: "SC Wholesale", amount: 18900, due: 8, status: "sent", stage: "Contract auto-attached" },
];

const CONTRACT_LOG = [
  { t: "07:22", who: "Kingston Group", msg: "Signed MSA · e-signature captured", type: "signed" },
  { t: "08:04", who: "Hilton Corp", msg: "Viewed pricing PDF · 4:12 dwell", type: "view" },
  { t: "08:31", who: "System → Lowcountry", msg: "Overdue: escalation queued (+5d)", type: "escalate" },
  { t: "09:03", who: "Auto → Lowcountry", msg: "Reminder SMS + email sent", type: "reminder" },
  { t: "09:41", who: "Marina Ventures", msg: "Paid $4,200 via ACH · reconciled", type: "paid" },
  { t: "10:12", who: "Quote Builder", msg: "New quote drafted: SC Wholesale · $12,400", type: "quote" },
  { t: "10:38", who: "Renewal → Coastal LLC", msg: "60-day auto-renewal notice fired", type: "renew" },
];

const badgeCls = (t) => ({
  signed: "text-emerald-300 border-emerald-500/50",
  view: "text-cyan-300 border-cyan-500/40",
  escalate: "text-red-400 border-red-500/50",
  reminder: "text-nex-gold border-nex-gold/50",
  paid: "text-emerald-300 border-emerald-500/40",
  quote: "text-nex-silver border-white/20",
  renew: "text-purple-300 border-purple-500/40",
}[t] || "text-nex-chrome border-white/10");

const CapitalDemo = () => {
  const [tick, setTick] = useState(0);
  // Dynamic quote calculator
  const [units, setUnits] = useState(50);
  const [tier, setTier] = useState("standard");

  useEffect(() => {
    const t = setInterval(() => setTick((i) => (i + 1) % CONTRACT_LOG.length), 2400);
    return () => clearInterval(t);
  }, []);

  const stats = useMemo(() => {
    const outstanding = INVOICES.filter((i) => i.status !== "paid").reduce((s, i) => s + i.amount, 0);
    const overdue = INVOICES.filter((i) => i.status === "overdue").length;
    return { outstanding, overdue };
  }, []);

  const quote = useMemo(() => {
    const rates = { standard: 199, premium: 349, enterprise: 599 };
    const per = rates[tier];
    const gross = units * per;
    const vol = units >= 100 ? 0.12 : units >= 50 ? 0.07 : 0;
    const disc = Math.round(gross * vol);
    return { gross, disc, net: gross - disc, per, vol: Math.round(vol * 100) };
  }, [units, tier]);

  return (
    <div className="card-industrial corner-tick relative overflow-hidden">
      {/* Window chrome */}
      <div className="flex items-center justify-between px-5 py-3 border-b border-white/10 bg-[#0B0F19]">
        <div className="flex items-center gap-3">
          <div className="flex gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-red-500/60" />
            <span className="w-2.5 h-2.5 rounded-full bg-yellow-500/60" />
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500/60" />
          </div>
          <span className="mono-body text-[11px]">nex://capital-engine/kingston-mercantile/finance</span>
        </div>
        <span className="mono-body text-[11px] flex items-center gap-2">
          <CircleDot size={10} className="text-nex-gold animate-pulse-gold" /> LIVE
        </span>
      </div>

      <div className="grid lg:grid-cols-12">
        {/* LEFT — invoices + quote */}
        <div className="lg:col-span-8 border-r border-white/10">
          {/* KPIs */}
          <div className="grid grid-cols-3 border-b border-white/10">
            {[
              { k: "AR Outstanding", v: `$${stats.outstanding.toLocaleString()}`, sub: "across 4 invoices" },
              { k: "Overdue Count", v: stats.overdue, sub: "auto-escalated", warn: stats.overdue > 0 },
              { k: "Avg DSO", v: "18d", sub: "was 34d before TEA", good: true },
            ].map((kpi, i) => (
              <div key={i} data-testid={`cd-kpi-${i}`} className={`p-6 ${i > 0 ? "border-l border-white/10" : ""}`}>
                <div className="mono-label mb-2">{kpi.k}</div>
                <div className={`serif-head text-3xl ${kpi.warn ? "text-red-400" : kpi.good ? "text-emerald-300" : "text-nex-silver"}`}>{kpi.v}</div>
                <div className="mono-body text-[10px] mt-1">{kpi.sub}</div>
              </div>
            ))}
          </div>

          {/* Invoice ledger */}
          <div className="p-6">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-3">
                <Receipt size={16} className="text-nex-gold" />
                <span className="mono-label">// Active Invoice Ledger</span>
              </div>
              <span className="mono-body text-[10px]">auto-sync · QuickBooks + Stripe</span>
            </div>
            <div className="border border-white/10">
              <div className="grid grid-cols-12 mono-body text-[10px] uppercase tracking-widest px-4 py-2 bg-[#0B0F19] border-b border-white/10">
                <div className="col-span-2">Invoice</div>
                <div className="col-span-3">Client</div>
                <div className="col-span-2 text-right">Amount</div>
                <div className="col-span-2 text-center">Due</div>
                <div className="col-span-3">Stage</div>
              </div>
              {INVOICES.map((row) => (
                <div
                  key={row.id}
                  data-testid={`cd-inv-${row.id}`}
                  className={`grid grid-cols-12 px-4 py-3 text-[13px] items-center border-b border-white/5 last:border-b-0 ${
                    row.status === "overdue" ? "bg-red-500/5" : row.status === "paid" ? "bg-emerald-500/5" : ""
                  }`}
                >
                  <div className="col-span-2 mono-body text-nex-gold text-[11px]">{row.id}</div>
                  <div className="col-span-3 text-nex-silver">{row.client}</div>
                  <div className="col-span-2 text-right font-mono text-nex-silver">${row.amount.toLocaleString()}</div>
                  <div className={`col-span-2 text-center font-mono ${row.due < 0 ? "text-red-400 font-bold" : row.due === 0 ? "text-emerald-300" : "text-nex-chrome"}`}>
                    {row.status === "paid" ? "✓" : row.due < 0 ? `${row.due}d` : `+${row.due}d`}
                  </div>
                  <div className="col-span-3 mono-body text-[11px]">{row.stage}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Dynamic quote calculator */}
          <div className="p-6 border-t border-white/10">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-3">
                <DollarSign size={16} className="text-nex-gold" />
                <span className="mono-label">// Dynamic Quote Builder</span>
              </div>
              <span className="mono-body text-[10px]">volume · tier · auto-apply</span>
            </div>
            <div className="grid md:grid-cols-2 gap-6 items-start">
              <div className="space-y-4">
                <div>
                  <label className="mono-label block mb-2">Units</label>
                  <div className="flex items-center gap-3">
                    <input
                      data-testid="cd-units"
                      type="range"
                      min={10}
                      max={200}
                      step={5}
                      value={units}
                      onChange={(e) => setUnits(Number(e.target.value))}
                      className="flex-1 accent-nex-gold"
                    />
                    <span className="serif-head text-2xl text-nex-silver w-16 text-right">{units}</span>
                  </div>
                </div>
                <div>
                  <label className="mono-label block mb-2">Tier</label>
                  <div className="flex gap-2">
                    {["standard", "premium", "enterprise"].map((t) => (
                      <button
                        key={t}
                        data-testid={`cd-tier-${t}`}
                        onClick={() => setTier(t)}
                        className={`px-3 py-2 mono-body text-[11px] uppercase tracking-widest border transition-colors ${
                          tier === t ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-silver hover:border-white/30"
                        }`}
                      >
                        {t}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
              <div className="border border-nex-gold/40 bg-nex-gold/5 p-5">
                <div className="mono-label mb-2">// Live Quote</div>
                <div className="space-y-2 mono-body text-[12px]">
                  <div className="flex justify-between">
                    <span>Base ({units} × ${quote.per})</span>
                    <span className="text-nex-silver">${quote.gross.toLocaleString()}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Volume disc. ({quote.vol}%)</span>
                    <span className="text-emerald-300">-${quote.disc.toLocaleString()}</span>
                  </div>
                  <div className="border-t border-white/10 my-2" />
                  <div className="flex justify-between items-baseline">
                    <span className="uppercase tracking-widest text-[10px] text-nex-chrome">Net</span>
                    <span className="serif-head text-3xl gold-text">${quote.net.toLocaleString()}</span>
                  </div>
                </div>
                <div className="mono-body text-[10px] mt-3 text-nex-muted">Auto-signed contract PDF ready on client acceptance.</div>
              </div>
            </div>
          </div>
        </div>

        {/* RIGHT — contract activity */}
        <div className="lg:col-span-4">
          <div className="p-6 border-b border-white/10 flex items-center gap-3">
            <FileSignature size={16} className="text-nex-gold" />
            <span className="mono-label">// Contract &amp; Cash Activity</span>
          </div>
          <div className="p-6 space-y-3 max-h-[640px] overflow-hidden">
            {CONTRACT_LOG.map((log, i) => {
              const active = i === tick;
              return (
                <AnimatePresence mode="wait" key={log.t + log.who}>
                  <motion.div
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: active ? 1 : 0.5, x: 0 }}
                    transition={{ duration: 0.4 }}
                    className={`border-l-2 pl-4 py-1 transition-colors ${active ? "border-nex-gold" : "border-white/10"}`}
                  >
                    <div className="flex items-center gap-3 mb-1">
                      <span className="mono-body text-[10px] text-nex-gold">{log.t}</span>
                      <span className={`mono-body text-[9px] uppercase tracking-widest px-2 py-0.5 border ${badgeCls(log.type)}`}>
                        {log.type}
                      </span>
                    </div>
                    <div className="mono-body text-[11px] text-nex-chrome">{log.who}</div>
                    <div className="text-nex-silver text-sm leading-snug mt-1">{log.msg}</div>
                  </motion.div>
                </AnimatePresence>
              );
            })}
          </div>
          <div className="p-4 border-t border-white/10 flex items-center gap-2">
            <TrendingUp size={12} className="text-nex-chrome" />
            <span className="mono-body text-[10px]">Renewal rate 94% · MRR $28.4k</span>
          </div>
        </div>
      </div>
    </div>
  );
};

export default CapitalDemo;
