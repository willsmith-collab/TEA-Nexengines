import React from "react";
import { Link } from "react-router-dom";
import { useLabel } from "@/lib/dynamicEngine";
import { useNexOs } from "@/lib/nexOs";
import { useDemoMode } from "@/lib/demoMode";
import { MousePointerClick, PlayCircle } from "lucide-react";
import SystemConsoleMenu from "@/components/nds/SystemConsoleMenu";

/**
 * Tier 0 — Global Header.
 * Brand anchor · LIVE indicator · LIVE/SANDBOX mode toggle · admin links.
 */
export default function NdsHeader() {
  const { schema, mode, setMode } = useNexOs();
  const demoMode = useDemoMode();
  const brand = schema?.brand || {};
  const wordmark = useLabel("nds.header.wordmark", brand.wordmark || "NEX//");
  const nameLabel = useLabel("nds.header.name", brand.name || "NexEngines");
  const statusLabel = useLabel("nds.header.status", "LIVE");
  const envLabel = useLabel("nds.header.env", (brand.environment || "sandbox").toUpperCase());
  const opsLabel = useLabel("nds.header.ops", "OPERATING SYSTEM · NDS-1");

  return (
    <header
      data-testid="nds-header"
      className="w-full border-b border-white/8"
    >
      <div className="w-full max-w-[1920px] mx-auto flex items-center justify-between gap-4 px-4 md:px-6 lg:px-10 py-5 flex-wrap">
        {/* Brand */}
        <Link to={demoMode ? "/demo" : "/os"} data-testid="nds-brand-link" className="flex items-center gap-3 group min-w-0">
          <div
            className="w-9 h-9 grid place-items-center bg-nex-gold text-nex-navy font-mono font-black text-sm"
            style={{ letterSpacing: "-0.02em" }}
          >
            X
          </div>
          <div className="flex flex-col leading-tight">
            <span className="nex-wordmark text-nex-silver text-lg tracking-tight">
              {wordmark}<span className="text-nex-gold">{nameLabel.replace("NexEngines", "engines")}</span>
            </span>
            <span className="nds-label-dim mt-0.5">{opsLabel}{demoMode ? " · PROSPECT DEMO" : ""}</span>
          </div>
        </Link>

        {/* Right rail */}
        <div className="flex items-center gap-2 flex-wrap justify-end shrink-0">
          {demoMode ? (
            <div
              className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1.5 border border-nex-gold/40 bg-nex-gold/10 text-nex-gold font-mono text-[0.6rem] tracking-[0.14em] uppercase"
              data-testid="nds-demo-hint"
              title="This is a live sandbox — try any card. Nothing you type gets saved."
            >
              <PlayCircle className="w-3 h-3" /> Live sandbox · click any card
            </div>
          ) : (
            <div
              className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1.5 border border-white/10 bg-white/[0.02] text-nex-muted font-mono text-[0.6rem] tracking-[0.14em] uppercase"
              data-testid="nds-edit-hint"
              title="Right-click any tile to edit its schema"
            >
              <MousePointerClick className="w-3 h-3" /> Right-click to edit
            </div>
          )}
          {/* LIVE / SANDBOX toggle — hidden in demo (always sandbox) */}
          {!demoMode && (
            <div
              className="inline-flex items-center gap-1 p-1 border border-white/10 bg-white/[0.02]"
              data-testid="nds-mode-toggle"
            >
              {["live", "sandbox"].map((m) => {
                const active = m === mode;
                return (
                  <button
                    key={m}
                    type="button"
                    data-testid={`nds-mode-${m}`}
                    data-active={active}
                    onClick={() => setMode(m)}
                    className={
                      active
                        ? "px-2 md:px-3 py-1 font-mono text-[0.6rem] md:text-[0.65rem] tracking-[0.14em] md:tracking-[0.24em] uppercase bg-nex-gold text-nex-navy"
                        : "px-2 md:px-3 py-1 font-mono text-[0.6rem] md:text-[0.65rem] tracking-[0.14em] md:tracking-[0.24em] uppercase text-nex-chrome hover:text-nex-silver"
                    }
                  >
                    {m}
                  </button>
                );
              })}
            </div>
          )}

          <div
            className="flex items-center gap-1.5 px-2 md:px-2.5 py-1.5 border border-emerald-500/30 bg-emerald-500/5"
            data-testid="nds-live-indicator"
          >
            <span className="nds-live-dot" />
            <span className="font-mono text-[0.6rem] md:text-[0.7rem] tracking-[0.14em] md:tracking-[0.24em] text-emerald-400 uppercase">
              {statusLabel}
            </span>
          </div>
          <div
            className="hidden sm:inline-flex px-2.5 py-1.5 border border-white/10 bg-white/[0.02] font-mono text-[0.65rem] md:text-[0.7rem] tracking-[0.14em] md:tracking-[0.24em] text-nex-chrome uppercase"
            data-testid="nds-env-badge"
          >
            ENV · {demoMode ? "DEMO" : envLabel}
          </div>
          {demoMode ? (
            <Link
              to="/#friction-audit"
              data-testid="nds-demo-cta"
              className="inline-flex items-center gap-2 px-3 py-1.5 bg-nex-gold text-nex-navy font-mono text-[0.6rem] md:text-[0.7rem] tracking-[0.14em] md:tracking-[0.24em] uppercase hover:bg-nex-goldbright transition-colors"
            >
              Book Your Engine
            </Link>
          ) : (
            <SystemConsoleMenu />
          )}
        </div>
      </div>
    </header>
  );
}
