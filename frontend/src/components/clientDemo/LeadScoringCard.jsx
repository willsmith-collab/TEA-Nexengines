/**
 * T1020cr · Lead Scoring & Intent Matrix
 *
 * Each lead is scored on three weighted axes: volume, risk, and
 * recency.  The operator can slide each weight live and the Hot /
 * Warm / Cold tier distribution recalculates instantly.  Score = Σ
 * (weight × normalized axis value).
 */
import React, { useMemo, useState } from "react";
import { toast } from "sonner";
import ActiveCardShell from "./ActiveCardShell";
import { Gauge, Flame, Snowflake, Wind, ArrowRight } from "lucide-react";

// Pretend "today" so recency math is deterministic in the demo.
const TODAY = new Date("2026-02-15");

const scoreOf = (lead, w) => {
  // Volume axis — 0..100 at $250k ceiling.
  const vAx = Math.min(100, (lead.volume / 250000) * 100);
  // Risk axis — inverted MCC proxy; demo uses volume variance.  All
  // leads get a baseline 70 minus 10 points if volume > 200k (higher
  // volume = more processor scrutiny), floor 30.
  const rAx = Math.max(30, 70 - (lead.volume > 200000 ? 10 : 0));
  // Recency axis — permits newer than 90d score higher.
  let recDays = 365;
  if (lead.permit && lead.permit !== "N/A") {
    const d = new Date(lead.permit);
    recDays = Math.max(0, Math.round((TODAY - d) / 86400000));
  }
  const recAx = Math.max(0, 100 - recDays / 3);
  const total =
    (w.volume * vAx + w.risk * rAx + w.recency * recAx) /
    Math.max(1, w.volume + w.risk + w.recency);
  return Math.round(total);
};

const tierOf = (score) => (score >= 70 ? "hot" : score >= 50 ? "warm" : "cold");

const TIER_META = {
  hot:  { label: "Hot",  Icon: Flame,     cls: "bg-rose-500/15 text-rose-300 border-rose-500/40" },
  warm: { label: "Warm", Icon: Wind,      cls: "bg-amber-500/15 text-amber-300 border-amber-500/40" },
  cold: { label: "Cold", Icon: Snowflake, cls: "bg-sky-500/15 text-sky-300 border-sky-500/40" },
};

export default function LeadScoringCard({ scoringPool, onPushToPipeline }) {
  const [w, setW] = useState({ volume: 50, risk: 20, recency: 30 });

  const scored = useMemo(
    () => scoringPool.map((l) => {
      const score = scoreOf(l, w);
      return { ...l, score, tier: tierOf(score) };
    }).sort((a, b) => b.score - a.score),
    [scoringPool, w]
  );

  const dist = useMemo(() => {
    const d = { hot: 0, warm: 0, cold: 0 };
    scored.forEach((l) => { d[l.tier] += 1; });
    return d;
  }, [scored]);

  const total = scored.length || 1;

  return (
    <ActiveCardShell
      id="T1020cr"
      kicker="SCORING MATRIX"
      title="Lead Scoring & Intent Matrix"
      Icon={Gauge}
    >
      {/* Weight sliders */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {["volume","risk","recency"].map((k) => (
          <label key={k} className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] tracking-[0.18em] uppercase text-slate-400">
                {k} weight
              </span>
              <span className="font-mono text-xs text-brand-cyan">{w[k]}</span>
            </div>
            <input
              data-testid={`veroogle-t1020-weight-${k}`}
              type="range"
              min={0}
              max={100}
              value={w[k]}
              onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })}
              className="w-full accent-brand-cyan"
            />
          </label>
        ))}
      </div>

      {/* Tier distribution bar */}
      <div className="mt-5">
        <div className="flex items-center justify-between mb-1.5">
          <span className="font-mono text-[10px] tracking-[0.18em] uppercase text-slate-400">Tier distribution</span>
          <span className="font-mono text-[10px] tracking-[0.18em] uppercase text-slate-500">{total} leads</span>
        </div>
        <div className="flex h-3 rounded-full overflow-hidden bg-white/5" data-testid="veroogle-t1020-dist">
          <div className="bg-rose-500/80" style={{ width: `${(dist.hot/total)*100}%` }} />
          <div className="bg-amber-500/80" style={{ width: `${(dist.warm/total)*100}%` }} />
          <div className="bg-sky-500/80" style={{ width: `${(dist.cold/total)*100}%` }} />
        </div>
        <div className="flex items-center gap-4 mt-2 font-mono text-[10px] tracking-[0.14em] uppercase">
          <span className="text-rose-300">Hot {dist.hot}</span>
          <span className="text-amber-300">Warm {dist.warm}</span>
          <span className="text-sky-300">Cold {dist.cold}</span>
        </div>
      </div>

      {/* Scored list */}
      <div className="mt-5 rounded-xl border border-white/8 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="veroogle-t1020-table">
            <thead>
              <tr className="text-left font-mono text-[10px] tracking-[0.18em] uppercase text-slate-500 border-b border-white/8">
                <th className="px-4 py-2 font-normal">Merchant</th>
                <th className="px-4 py-2 font-normal text-right">Est. Monthly</th>
                <th className="px-4 py-2 font-normal text-right">Score</th>
                <th className="px-4 py-2 font-normal">Tier</th>
                <th className="px-4 py-2 font-normal text-right">·</th>
              </tr>
            </thead>
            <tbody>
              {scored.length === 0 && (
                <tr><td colSpan={5} className="px-4 py-8 text-center text-slate-500 text-xs">Push leads from T1010cr to begin scoring.</td></tr>
              )}
              {scored.map((lead, i) => {
                const meta = TIER_META[lead.tier];
                const Icon = meta.Icon;
                return (
                  <tr key={i} data-testid={`veroogle-t1020-row-${i}`} className="border-b border-white/5 hover:bg-white/[0.03] transition">
                    <td className="px-4 py-2.5 text-white font-medium">{lead.name}</td>
                    <td className="px-4 py-2.5 text-right text-slate-400 font-mono">${lead.volume.toLocaleString()}</td>
                    <td className="px-4 py-2.5 text-right text-brand-cyan font-mono">{lead.score}</td>
                    <td className="px-4 py-2.5">
                      <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border font-mono text-[9px] tracking-[0.18em] uppercase ${meta.cls}`}>
                        <Icon className="w-3 h-3" /> {meta.label}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <button
                        onClick={() => { onPushToPipeline?.(lead); toast.success(`${lead.name} pushed to pipeline`); }}
                        className="inline-flex items-center gap-1 text-brand-emerald hover:text-emerald-300 font-mono text-[10px] tracking-[0.14em] uppercase transition"
                      >
                        Pipeline <ArrowRight className="w-3 h-3" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </ActiveCardShell>
  );
}
