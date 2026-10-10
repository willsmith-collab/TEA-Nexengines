/**
 * PhaseStubCard — compact tile for Phases 2–5. Shows the card ID,
 * title, phase badge, and a "LISTENING FOR PHASE 1 HANDOFF" strip so
 * the prospect sees the roadmap without us faking logic we haven't
 * built. Uses the same glass-morphism chrome as the real NDS cards.
 */
import React from "react";
import { Radio } from "lucide-react";

export default function PhaseStubCard({ id, title, hint, Icon }) {
  return (
    <div
      data-testid={`veroogle-stub-${id.toLowerCase()}`}
      className="relative rounded-xl border border-white/8 bg-navy-900/40 backdrop-blur-md px-4 py-4 flex flex-col gap-3 overflow-hidden group hover:border-white/15 transition"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="w-9 h-9 rounded-lg bg-white/5 border border-white/10 flex items-center justify-center shrink-0 text-slate-400">
          {Icon ? <Icon className="w-4 h-4" /> : <Radio className="w-4 h-4" />}
        </div>
        <span className="font-mono text-[9px] tracking-[0.18em] uppercase text-slate-500">
          {id}
        </span>
      </div>
      <div className="min-w-0">
        <div className="font-semibold text-slate-200 text-sm leading-tight">{title}</div>
        {hint && (
          <div className="text-slate-500 text-xs mt-1 leading-snug">{hint}</div>
        )}
      </div>
      <div className="mt-auto pt-2 border-t border-white/8 flex items-center gap-1.5">
        <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
        <span className="font-mono text-[9px] tracking-[0.18em] uppercase text-amber-400/80">
          Listening · Phase 1 handoff
        </span>
      </div>
    </div>
  );
}
