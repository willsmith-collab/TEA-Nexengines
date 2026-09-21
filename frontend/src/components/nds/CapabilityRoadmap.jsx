import React, { useRef } from "react";
import * as LucideIcons from "lucide-react";
import { ArrowUpRight, Circle, Pencil } from "lucide-react";
import { useNexOs } from "@/lib/nexOs";
import { useLabel, Section } from "@/lib/dynamicEngine";
import { useNdsEditor, useTileHandlers } from "@/lib/ndsEditor";

/** "clipboard-list" → ClipboardList. Fallback to Grid3x3. */
const iconFor = (name) => {
  if (!name) return LucideIcons.Grid3x3;
  const pascal = name.split("-").map((s) => s[0]?.toUpperCase() + s.slice(1)).join("");
  return LucideIcons[pascal] || LucideIcons.Grid3x3;
};

/**
 * Category → accent-color tokens. Each entry defines the top-border stripe,
 * icon tint, cursor-spotlight color and edge glow used when the tile is
 * ACTIVE. Keeping the palette in one place makes theme tweaks trivial.
 *
 * Category assignment is by cap_id so it stays stable even if labels/order
 * change through the schema editor.
 */
const CATEGORIES = {
  financial: { bar: "from-emerald-500 to-emerald-300",  icon: "text-emerald-600",  spot: "rgba(16,185,129,0.20)",  glow: "rgba(16,185,129,0.35)" },
  ops:       { bar: "from-cyan-500    to-cyan-300",     icon: "text-cyan-600",     spot: "rgba(34,211,238,0.20)",  glow: "rgba(34,211,238,0.35)" },
  data:      { bar: "from-violet-500  to-fuchsia-400",  icon: "text-violet-600",   spot: "rgba(139,92,246,0.22)",  glow: "rgba(139,92,246,0.40)" },
  comms:     { bar: "from-amber-500   to-yellow-300",   icon: "text-amber-600",    spot: "rgba(245,158,11,0.20)",  glow: "rgba(245,158,11,0.35)" },
  people:    { bar: "from-rose-500    to-pink-300",     icon: "text-rose-600",     spot: "rgba(244,63,94,0.20)",   glow: "rgba(244,63,94,0.35)" },
  content:   { bar: "from-sky-500     to-indigo-300",   icon: "text-sky-600",      spot: "rgba(56,189,248,0.20)",  glow: "rgba(56,189,248,0.35)" },
  system:    { bar: "from-nex-violet  to-nex-gold",     icon: "text-nex-navy",     spot: "rgba(124,92,255,0.18)",  glow: "rgba(212,175,55,0.30)" },
  custom:    { bar: "from-nex-violet  to-fuchsia-500",  icon: "text-nex-violet",   spot: "rgba(124,92,255,0.22)",  glow: "rgba(124,92,255,0.40)" },
};

const CAP_CATEGORY = {
  cap_01: "system",   cap_02: "ops",       cap_03: "people",   cap_04: "financial",
  cap_05: "financial",cap_06: "content",   cap_07: "data",     cap_08: "ops",
  cap_09: "system",   cap_10: "people",    cap_11: "data",     cap_12: "system",
  cap_13: "comms",    cap_14: "content",   cap_15: "people",   cap_16: "data",
  cap_17: "financial",cap_18: "financial", cap_19: "financial",cap_20: "system",
  cap_21: "custom",   cap_22: "custom",    cap_23: "custom",   cap_24: "custom",
};

/** Flat dollar price per tier. The row chip surfaces this so the client
 *  reads pricing at a glance without hunting each per-tile credit badge. */
const TIER_PRICE = { 1: 500, 2: 500, 3: 750, 4: 750, 5: 1000, 6: 1500 };

/** Left-chip color tokens. Mirrors the per-tile TierBadge palette and adds
 *  a violet stop for T6 Custom. Uses gradient for the vertical rail. */
const TIER_CHIP = {
  1: { from: "from-emerald-500", to: "to-emerald-300", text: "text-emerald-950",  ring: "ring-emerald-500/40" },
  2: { from: "from-sky-500",     to: "to-sky-300",     text: "text-sky-950",      ring: "ring-sky-500/40"     },
  3: { from: "from-amber-500",   to: "to-amber-300",   text: "text-amber-950",    ring: "ring-amber-500/40"   },
  4: { from: "from-orange-500",  to: "to-orange-300",  text: "text-orange-950",   ring: "ring-orange-500/40"  },
  5: { from: "from-red-500",     to: "to-red-300",     text: "text-red-50",       ring: "ring-red-500/40"     },
  6: { from: "from-nex-violet",  to: "to-nex-gold",    text: "text-white",        ring: "ring-nex-violet/50"  },
};

/**
 * Tier 3 — 20-Capability Roadmap.
 *
 * Visual upgrade:
 *   • Category-colored top border stripe + icon tint
 *   • Glowing ACTIVE pill (pulsing green dot) or muted STANDBY pill
 *   • Live per-tile metric line pulled from /api/nex-os/capability-metrics
 *   • Radial cursor spotlight that tracks the mouse
 *   • Soft hover lift with an ambient category-tinted shadow
 *
 * Interaction: left-click fires the functional action popup; right-click
 * (or long-press) opens the Quick-Edit schema window. Unchanged.
 */
export default function CapabilityRoadmap() {
  const { currentVertical, capMetrics } = useNexOs();
  const { fireTileAction, openTileEditor } = useNdsEditor();
  const kicker = useLabel("nds.caps.kicker", "// FULL PLATFORM ROADMAP · 20 CAPABILITIES");
  const heading = useLabel("nds.caps.heading", "Modular capabilities. One universal grid.");
  const subheading = useLabel(
    "nds.caps.subheading",
    "The 10 steps above are the sequence — these 20 are every operational surface we deploy for your business.",
  );
  const caps = currentVertical?.capabilities || [];

  // Group caps by build_tier so we can render a labeled row per tier with
  // a sticky left price chip. Preserve schema order inside each tier so the
  // operator's chosen ordering still holds.
  const byTier = new Map();
  for (const cap of caps) {
    const tier = cap.build_tier || 3;
    if (!byTier.has(tier)) byTier.set(tier, []);
    byTier.get(tier).push(cap);
  }
  const tierRows = [...byTier.entries()].sort((a, b) => a[0] - b[0]);

  return (
    <section data-testid="nds-capabilities" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">{kicker}</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">
          {heading}
        </h2>
        <p className="text-nex-chrome text-sm max-w-3xl">{subheading}</p>
      </div>
      <div className="flex flex-col gap-4">
        {tierRows.map(([tier, tierCaps]) => (
          <TierRow key={`tier-${tier}`} tier={tier} caps={tierCaps} currentVertical={currentVertical} capMetrics={capMetrics} fireTileAction={fireTileAction} openTileEditor={openTileEditor} />
        ))}
        {caps.length === 0 && (
          <div className="nds-card p-8 text-center font-mono text-sm text-nex-navy" data-testid="nds-caps-empty">
            Loading capabilities…
          </div>
        )}
      </div>
    </section>
  );
}

/** One tier row = vertical price chip on the left + a grid of cards on the
 *  right. On mobile the chip stacks above the grid. */
function TierRow({ tier, caps, currentVertical, capMetrics, fireTileAction, openTileEditor }) {
  const chip = TIER_CHIP[tier] || TIER_CHIP[3];
  const price = TIER_PRICE[tier];
  return (
    <div className="flex flex-col sm:flex-row gap-3" data-testid={`nds-cap-tier-row-${tier}`}>
      <TierPriceChip tier={tier} price={price} chip={chip} count={caps.length} />
      <div className="flex-1 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
        {caps.map((cap) => {
          const target = currentVertical ? { kind: "capability", verticalId: currentVertical.id, itemId: cap.id } : null;
          const category = CATEGORIES[CAP_CATEGORY[cap.id] || "system"];
          const metric = capMetrics?.[cap.id];
          const isLive = metric?.is_live !== undefined ? metric.is_live : cap.tone === "live";
          return (
            <Section scope="nds_capability" id={cap.id} key={cap.id}>
              <CapabilityTile
                cap={cap}
                target={target}
                category={category}
                metric={metric}
                isLive={isLive}
                onAction={() => fireTileAction({
                  kind:        cap.modal_kind || "open_module",
                  title:       cap.label,
                  description: cap.description,
                  href:        cap.href,
                })}
                onEdit={openTileEditor}
              />
            </Section>
          );
        })}
      </div>
    </div>
  );
}

/** Vertical pill on the left of each tier row: dollar amount stacked on top,
 *  T# on the bottom, gradient bar matches the tier accent. Sticky within the
 *  row so the chip stays anchored while scrolling long grids on mobile. */
function TierPriceChip({ tier, price, chip, count }) {
  return (
    <div
      className={`shrink-0 w-full sm:w-14 rounded-md ring-1 ${chip.ring} bg-gradient-to-b ${chip.from} ${chip.to} ${chip.text} shadow-md flex sm:flex-col items-center justify-center sm:justify-between gap-2 sm:gap-1 sm:py-3 py-2 px-3 sm:px-1`}
      data-testid={`nds-tier-chip-${tier}`}
      title={`Tier ${tier} — $${price?.toLocaleString?.() || price} per capability`}
    >
      <div className="font-mono font-bold text-[0.95rem] sm:text-base tracking-tight leading-none">
        ${price?.toLocaleString?.() || price}
      </div>
      <div className="font-mono text-[0.6rem] tracking-[0.16em] uppercase opacity-80 leading-none">
        Tier {tier}
      </div>
      <div className="hidden sm:block font-mono text-[0.55rem] tracking-[0.14em] uppercase opacity-70 leading-none">
        {count} {count === 1 ? "cap" : "caps"}
      </div>
    </div>
  );
}

function CapabilityTile({ cap, target, category, metric, isLive, onAction, onEdit }) {
  const Icon = iconFor(cap.icon);
  const tileHandlers = useTileHandlers({ target, onEdit });
  const ref = useRef(null);

  // Radial cursor spotlight — updates two CSS vars so the ::before mask
  // tracks the mouse without a re-render on every mousemove.
  const onMove = (e) => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty("--spot-x", `${e.clientX - r.left}px`);
    el.style.setProperty("--spot-y", `${e.clientY - r.top}px`);
  };

  return (
    <div
      ref={ref}
      onClick={onAction}
      onMouseMove={onMove}
      {...tileHandlers}
      data-testid={`nds-cap-${cap.id}`}
      data-live={isLive ? "true" : "false"}
      className="nds-cap-tile group relative pt-4 pb-3 px-4 flex flex-col gap-2 cursor-pointer transition-all duration-300 hover:-translate-y-0.5"
      style={{
        "--spot-color": category.spot,
        "--glow-color": isLive ? category.glow : "rgba(148, 163, 184, 0.12)",
      }}
      title="Click to open · Right-click to edit"
    >
      {/* Category accent bar */}
      <span className={`absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r ${category.bar}`} />

      {/* Row: icon + tier badge + status pill */}
      <div className="flex items-start justify-between gap-2 relative z-[1]">
        <div className={`w-8 h-8 grid place-items-center border border-nex-navy/15 bg-white/60 ${category.icon}`}>
          <Icon className="w-3.5 h-3.5" strokeWidth={1.8} />
        </div>
        <div className="flex items-center gap-1.5">
          <TierBadge tier={cap.build_tier} credits={cap.est_credits} />
          <StatusPill isLive={isLive} tone={cap.tone} />
        </div>
      </div>

      {/* Title + pencil edit icon */}
      <div className="flex items-start justify-between gap-2 relative z-[1]">
        <div className="font-serif text-[0.95rem] font-bold text-nex-navy leading-tight flex-1">
          {cap.label}
        </div>
        <button
          type="button"
          onClick={(e) => { e.stopPropagation(); onEdit?.(target); }}
          data-testid={`nds-cap-pencil-${cap.id}`}
          title="Edit label"
          className="opacity-0 group-hover:opacity-100 w-6 h-6 grid place-items-center border border-nex-navy/15 bg-white text-nex-navy/70 hover:text-nex-violet hover:border-nex-violet/60 transition-all shrink-0"
        >
          <Pencil className="w-3 h-3" strokeWidth={2} />
        </button>
      </div>

      {/* Description */}
      {cap.description && (
        <p className="text-[0.75rem] text-nex-navy/70 leading-snug min-h-[2.4rem] relative z-[1]">
          {cap.description}
        </p>
      )}

      {/* Live metric */}
      <div className="pt-1.5 border-t border-nex-navy/8 flex items-center justify-between relative z-[1]">
        <span
          className="font-mono text-[0.6rem] tracking-[0.14em] uppercase text-nex-navy/60 truncate"
          data-testid={`nds-cap-metric-${cap.id}`}
        >
          {metric?.metric || cap.status || "READY"}
        </span>
        <span
          className="inline-flex items-center gap-1 text-nex-violet font-mono text-[0.6rem] tracking-[0.14em] uppercase group-hover:text-nex-navy transition-colors"
          data-testid={`nds-cap-cta-${cap.id}`}
        >
          Open <ArrowUpRight className="w-3 h-3" />
        </span>
      </div>
    </div>
  );
}

/** Small pastel pill showing build tier T1-T5 + estimated credit cost.
 *  Colors go emerald (cheap) → red (expensive) so operators can pattern-match
 *  pricing at a glance without reading the number. */
function TierBadge({ tier, credits }) {
  if (!tier) return null;
  const styles = {
    1: "border-emerald-500/50 bg-emerald-500/10 text-emerald-700",
    2: "border-sky-500/50    bg-sky-500/10    text-sky-700",
    3: "border-amber-500/50  bg-amber-500/10  text-amber-700",
    4: "border-orange-500/50 bg-orange-500/10 text-orange-700",
    5: "border-red-500/50    bg-red-500/10    text-red-700",
    6: "border-nex-violet/60 bg-nex-violet/10 text-nex-violet",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 px-1.5 py-[3px] border font-mono ${styles[tier] || styles[3]}`}
      style={{ fontSize: "0.55rem" }}
      data-testid={`nds-cap-tier`}
      title={`Build tier ${tier} · est. ${credits} credits`}
    >
      <span className="font-bold tracking-[0.14em] uppercase">T{tier}</span>
      {credits != null && <span className="tracking-[0.14em]">{credits}cr</span>}
    </span>
  );
}

function StatusPill({ isLive, tone }) {
  if (isLive) {
    return (
      <span
        className="inline-flex items-center gap-1.5 px-2 py-[3px] border border-emerald-500/40 bg-emerald-500/10 text-emerald-700"
        data-testid="nds-cap-status-live"
        style={{ fontSize: "0.55rem" }}
      >
        <span className="relative flex w-1.5 h-1.5">
          <span className="absolute inset-0 rounded-full bg-emerald-400 animate-ping opacity-75" />
          <span className="relative rounded-full w-1.5 h-1.5 bg-emerald-500" />
        </span>
        <span className="font-mono tracking-[0.14em] uppercase">Active</span>
      </span>
    );
  }
  const isWip = tone === "wip";
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-[3px] border ${isWip ? "border-amber-500/40 bg-amber-500/10 text-amber-700" : "border-nex-navy/25 bg-nex-navy/5 text-nex-navy/65"}`}
      data-testid="nds-cap-status-standby"
      style={{ fontSize: "0.55rem" }}
    >
      <Circle className="w-1.5 h-1.5" fill="currentColor" strokeWidth={0} />
      <span className="font-mono tracking-[0.14em] uppercase">
        {isWip ? "In Build" : "Standby"}
      </span>
    </span>
  );
}
