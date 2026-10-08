/**
 * DemoTopBar — tiny shared top bar used on every /demos* surface so a
 * visitor can always jump back to the marketing homepage. Keeps the
 * glass-morphism aesthetic consistent across the directory, unlock,
 * and client-demo pages.
 */
import React from "react";
import { Link } from "react-router-dom";
import { Home, Cpu } from "lucide-react";

export default function DemoTopBar() {
  return (
    <div
      data-testid="demo-top-bar"
      className="w-full border-b border-white/8 bg-navy-900/80 backdrop-blur-md sticky top-0 z-30"
    >
      <div className="max-w-6xl mx-auto flex items-center justify-between gap-4 px-6 md:px-10 py-3">
        <Link
          to="/"
          data-testid="demo-top-bar-home"
          className="inline-flex items-center gap-2 text-slate-200 hover:text-brand-cyan transition group"
          title="Back to Nexengines home"
        >
          <div className="w-7 h-7 rounded-md bg-gradient-to-tr from-brand-blue via-brand-cyan to-brand-emerald flex items-center justify-center">
            <Cpu className="w-4 h-4 text-navy-950" />
          </div>
          <span className="font-mono text-[11px] tracking-[0.18em] uppercase">
            Nexengines
          </span>
        </Link>
        <Link
          to="/"
          data-testid="demo-top-bar-home-btn"
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/5 hover:bg-white/10 text-slate-200 hover:text-white border border-white/10 hover:border-white/30 font-mono text-[11px] tracking-[0.14em] uppercase transition"
        >
          <Home className="w-3.5 h-3.5" /> Home
        </Link>
      </div>
    </div>
  );
}
