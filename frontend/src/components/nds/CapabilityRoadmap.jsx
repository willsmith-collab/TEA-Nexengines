import React from "react";
import * as LucideIcons from "lucide-react";
import { ArrowUpRight } from "lucide-react";
import { useNexOs } from "@/lib/nexOs";
import { useLabel, Section } from "@/lib/dynamicEngine";
import { useNdsEditor, useTileHandlers } from "@/lib/ndsEditor";

const TONE_CLASS = {
  live:   "nds-pill--live",
  wip:    "nds-pill--wip",
  queued: "nds-pill--queued",
  dim:    "nds-pill--dim",
};

/** "clipboard-list" → ClipboardList. */
const iconFor = (name) => {
  if (!name) return LucideIcons.Grid3x3;
  const pascal = name.split("-").map((s) => s[0]?.toUpperCase() + s.slice(1)).join("");
  return LucideIcons[pascal] || LucideIcons.Grid3x3;
};

/**
 * Tier 3 — 20-Capability Roadmap.
 * 4-column grid on desktop. Left-click fires the functional action (Brief
 * Intake, New Contact, SMS, deep link). Right-click / long-press opens the
 * Quick-Edit schema window.
 */
export default function CapabilityRoadmap() {
  const { currentVertical } = useNexOs();
  const { fireTileAction, openTileEditor } = useNdsEditor();
  const kicker = useLabel("nds.caps.kicker", "// FULL PLATFORM ROADMAP · 20 CAPABILITIES");
  const heading = useLabel("nds.caps.heading", "Modular capabilities. One universal grid.");
  const subheading = useLabel(
    "nds.caps.subheading",
    "The 10 steps above are the sequence — these 20 are every operational surface we deploy for your business.",
  );
  const caps = currentVertical?.capabilities || [];

  return (
    <section data-testid="nds-capabilities" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">{kicker}</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">
          {heading}
        </h2>
        <p className="text-nex-chrome text-sm max-w-3xl">{subheading}</p>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
        {caps.map((cap) => {
          const target = currentVertical ? { kind: "capability", verticalId: currentVertical.id, itemId: cap.id } : null;
          return (
            <Section scope="nds_capability" id={cap.id} key={cap.id}>
              <CapabilityTile
                cap={cap}
                target={target}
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
        {caps.length === 0 && (
          <div className="col-span-4 nds-card p-8 text-center font-mono text-sm text-nex-navy" data-testid="nds-caps-empty">
            Loading capabilities…
          </div>
        )}
      </div>
    </section>
  );
}

function CapabilityTile({ cap, target, onAction, onEdit }) {
  const Icon = iconFor(cap.icon);
  const tileHandlers = useTileHandlers({ target, onEdit });

  return (
    <div
      onClick={onAction}
      {...tileHandlers}
      data-testid={`nds-cap-${cap.id}`}
      className="nds-card relative pt-4 pb-3 px-4 flex flex-col gap-2 cursor-pointer transition-all duration-200 hover:-translate-y-0.5 hover:shadow-[0_18px_40px_rgba(124,92,255,0.20)] hover:border-nex-violet/40"
      title="Click to open · Right-click to edit"
    >
      {/* Purple accent bar top */}
      <span className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-nex-violet via-nex-violet to-nex-gold" />

      {/* Icon + status pill row */}
      <div className="flex items-start justify-between">
        <div className="w-8 h-8 grid place-items-center border border-nex-navy/15 bg-nex-navy/[0.03] text-nex-navy">
          <Icon className="w-3.5 h-3.5" strokeWidth={1.8} />
        </div>
        <span
          className={`nds-pill ${TONE_CLASS[cap.tone] || "nds-pill--dim"} whitespace-nowrap`}
          style={{ padding: "3px 8px", fontSize: "0.55rem" }}
          data-testid={`nds-cap-status-${cap.id}`}
        >
          {cap.status}
        </span>
      </div>

      {/* Title */}
      <div className="font-serif text-[0.95rem] font-bold text-nex-navy leading-tight">
        {cap.label}
      </div>

      {/* Description */}
      {cap.description && (
        <p className="text-[0.75rem] text-nex-navy/70 leading-snug min-h-[2.4rem]">{cap.description}</p>
      )}

      {/* CTA */}
      <div className="mt-auto pt-1.5 border-t border-nex-navy/8">
        <span
          className="inline-flex items-center gap-1 text-nex-violet font-mono text-[0.6rem] tracking-[0.14em] uppercase"
          data-testid={`nds-cap-cta-${cap.id}`}
        >
          Open ›
          <ArrowUpRight className="w-3 h-3" />
        </span>
      </div>
    </div>
  );
}
