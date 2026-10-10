/**
 * TourControlStrip — top strip that lives directly under the DemoTopBar
 * on the VEROOGLE canvas and exposes the AUTO / MANUAL buttons the
 * sales rep uses to launch the guided tour. Sticks to the top of the
 * viewport so a rep can relaunch mid-pitch.
 */
import React from "react";
import { useGuidedTour } from "@/lib/guidedTour";
import { PlayCircle, Hand, Square, Mic } from "lucide-react";

export default function TourControlStrip() {
  const { isActive, start, stop, mode, step, script } = useGuidedTour();

  return (
    <div
      data-testid="veroogle-tour-strip"
      className="w-full border-b border-white/8 bg-[#0B0F19]/80 backdrop-blur-md"
    >
      <div className="max-w-7xl mx-auto flex items-center justify-between gap-4 px-6 md:px-10 py-2.5">
        <div className="flex items-center gap-2 text-slate-300">
          <Mic className="w-3.5 h-3.5 text-brand-cyan" />
          <span className="font-mono text-[10px] tracking-[0.18em] uppercase text-slate-400">
            Guided Demo
          </span>
          {isActive && (
            <span className="font-mono text-[10px] tracking-[0.18em] uppercase text-brand-cyan ml-2">
              · {mode.toUpperCase()} · Step {step + 1} / {script.length}
            </span>
          )}
        </div>

        {!isActive ? (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => start("auto")}
              data-testid="veroogle-tour-start-auto"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gradient-to-r from-brand-blue to-brand-cyan hover:brightness-110 text-navy-950 font-mono text-[11px] font-semibold tracking-[0.14em] uppercase transition shadow-lg shadow-cyan-500/20"
            >
              <PlayCircle className="w-3.5 h-3.5" /> Auto Demo
            </button>
            <button
              type="button"
              onClick={() => start("manual")}
              data-testid="veroogle-tour-start-manual"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/5 hover:bg-brand-cyan/10 text-slate-200 hover:text-brand-cyan border border-white/10 hover:border-brand-cyan/50 font-mono text-[11px] font-semibold tracking-[0.14em] uppercase transition"
            >
              <Hand className="w-3.5 h-3.5" /> Manual Demo
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={stop}
            data-testid="veroogle-tour-strip-stop"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/40 font-mono text-[11px] font-semibold tracking-[0.14em] uppercase transition"
          >
            <Square className="w-3.5 h-3.5" /> End Tour
          </button>
        )}
      </div>
    </div>
  );
}
