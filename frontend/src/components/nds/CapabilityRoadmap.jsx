import React from "react";
import * as LucideIcons from "lucide-react";
import { ArrowUpRight, Grid3x3 } from "lucide-react";
import { useNexOs } from "@/lib/nexOs";
import { useLabel, Section } from "@/lib/dynamicEngine";
import { useNdsEditor, useSingleOrDoubleClick } from "@/lib/ndsEditor";

const TONE_CLASS = {
  live:   "nds-pill--live",
  wip:    "nds-pill--wip",
  queued: "nds-pill--queued",
  dim:    "nds-pill--dim",
};

/**
 * Convert lucide kebab-case names to React components.
 * "clipboard-list" → ClipboardList.
 */
const iconFor = (name) => {
  if (!name) return LucideIcons.Grid3x3;
  const pascal = name.split("-").map((s) => s[0]?.toUpperCase() + s.slice(1)).join("");
  return LucideIcons[pascal] || LucideIcons.Grid3x3;
};

/**
 * Tier 3 — 20-Capability Roadmap.
 *
 * Proprietary visual: 3-column white-card grid. Each tile:
 *   • Purple accent bar along the top
 *   • Icon in a bordered box (top-left)
 *   • Status pill (top-right)
 *   • Title in serif
 *   • Short description
 *   • "Open live demo ›" CTA at the bottom that fires the tile's `modal_kind`
 *     action (real work: friction audit intake, new contact, etc.) — NOT a
 *     label editor. Label edits happen through Edit Mode.
 */
export default function CapabilityRoadmap() {
  const { currentVertical } = useNexOs();
  const { editMode, openQuickEdit, openInWorkbench, fireAction } = useNdsEditor();
  const kicker = useLabel("nds.caps.kicker", "// FULL PLATFORM ROADMAP · 20 CAPABILITIES");
  const heading = useLabel("nds.caps.heading", "Modular capabilities. One universal grid.");
  const subheading = useLabel(
    "nds.caps.subheading",
    "The 10 steps above are the sequence — these 20 are every operational surface we deploy for your business.",
  );
  const caps = currentVertical?.capabilities || [];

  const doAction = (cap) => {
    fireAction({
      kind:        cap.modal_kind || "open_module",
      title:       cap.label,
      description: cap.description,
      href:        cap.href,
    });
  };

  return (
    <section data-testid="nds-capabilities" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">{kicker}</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">
          {heading}
        </h2>
        <p className="text-nex-chrome text-sm max-w-3xl">{subheading}</p>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {caps.map((cap) => {
          const target = currentVertical ? { kind: "capability", verticalId: currentVertical.id, itemId: cap.id } : null;
          return (
            <Section scope="nds_capability" id={cap.id} key={cap.id}>
              <CapabilityTile
                cap={cap}
                target={target}
                editMode={editMode}
                openQuickEdit={openQuickEdit}
                openInWorkbench={openInWorkbench}
                onAction={doAction}
              />
            </Section>
          );
        })}
        {caps.length === 0 && (
          <div className="col-span-3 nds-card p-8 text-center font-mono text-sm text-nex-navy" data-testid="nds-caps-empty">
            Loading capabilities…
          </div>
        )}
      </div>
    </section>
  );
}

function CapabilityTile({ cap, target, editMode, openQuickEdit, openInWorkbench, onAction }) {
  const Icon = iconFor(cap.icon);
  const editHandlers = useSingleOrDoubleClick({
    onSingle: () => target && openQuickEdit(target),
    onDouble: () => target && openInWorkbench(target),
    enabled: editMode && !!target,
  });

  const handleClick = editMode ? undefined : () => onAction(cap);

  return (
    <div
      {...(editMode ? editHandlers : { onClick: handleClick })}
      data-testid={`nds-cap-${cap.id}`}
      data-editable={editMode ? "true" : "false"}
      className={`nds-card relative pt-5 pb-4 px-5 flex flex-col gap-3 cursor-pointer transition-all duration-200 ${editMode ? "hover:ring-2 hover:ring-nex-gold/50" : "hover:-translate-y-0.5 hover:shadow-[0_18px_40px_rgba(124,92,255,0.20)] hover:border-nex-violet/40"}`}
    >
      {/* Purple accent bar top */}
      <span className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-nex-violet via-nex-violet to-nex-gold" />

      {/* Row: icon + status pill */}
      <div className="flex items-start justify-between">
        <div className="w-10 h-10 grid place-items-center border border-nex-navy/15 bg-nex-navy/[0.03] text-nex-navy">
          <Icon className="w-4 h-4" strokeWidth={1.8} />
        </div>
        <span
          className={`nds-pill ${TONE_CLASS[cap.tone] || "nds-pill--dim"} whitespace-nowrap`}
          style={{ padding: "4px 10px", fontSize: "0.6rem" }}
          data-testid={`nds-cap-status-${cap.id}`}
        >
          {cap.status}
        </span>
      </div>

      {/* Title */}
      <div className="font-serif text-[1.05rem] font-bold text-nex-navy leading-tight">
        {cap.label}
      </div>

      {/* Description */}
      {cap.description && (
        <p className="text-sm text-nex-navy/70 leading-snug min-h-[2.6rem]">{cap.description}</p>
      )}

      {/* CTA */}
      <div className="mt-auto pt-2 border-t border-nex-navy/8">
        <span
          className="inline-flex items-center gap-1.5 text-nex-violet font-mono text-[0.7rem] tracking-[0.14em] uppercase"
          data-testid={`nds-cap-cta-${cap.id}`}
        >
          {editMode ? "Edit tile ›" : "Open live demo ›"}
          <ArrowUpRight className="w-3.5 h-3.5" />
        </span>
      </div>
    </div>
  );
}
