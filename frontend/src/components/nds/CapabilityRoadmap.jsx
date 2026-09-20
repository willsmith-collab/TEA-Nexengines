import React from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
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
 * Tier 3 — 20-Capability Full Platform Roadmap (3-column grid).
 * When a tile carries an `href`, it becomes a Link that deep-links to the
 * matching admin module — turning /os into the platform's nav hub.
 */
export default function CapabilityRoadmap() {
  const { currentVertical } = useNexOs();
  const { editMode, openQuickEdit, openInWorkbench } = useNdsEditor();
  const kicker = useLabel("nds.caps.kicker", "// 20-CAPABILITY PLATFORM ROADMAP");
  const heading = useLabel("nds.caps.heading", "Modular capabilities. One universal grid.");
  const caps = currentVertical?.capabilities || [];

  return (
    <section data-testid="nds-capabilities" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">{kicker}</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">
          {heading}
        </h2>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {caps.map((cap, i) => {
          const editTarget = currentVertical ? { kind: "capability", verticalId: currentVertical.id, itemId: cap.id } : null;
          // In edit mode, ALWAYS render as a div with click handlers, so we
          // never accidentally navigate away from /os while editing.
          if (editMode && editTarget) {
            return (
              <Section scope="nds_capability" id={cap.id} key={cap.id}>
                <EditableCapTile cap={cap} i={i} editTarget={editTarget} />
              </Section>
            );
          }

          const clickable = !!cap.href;
          const isExternalHash = cap.href && cap.href.startsWith("/#");
          const Tag = clickable ? (isExternalHash ? "a" : Link) : "div";
          const props = clickable
            ? (isExternalHash ? { href: cap.href } : { to: cap.href })
            : {};
          return (
            <Section scope="nds_capability" id={cap.id} key={cap.id}>
              <Tag
                {...props}
                className={`nds-card-dark p-4 flex items-center justify-between gap-3 transition-all duration-200 no-underline text-nex-silver ${clickable ? "hover:border-nex-gold/50 hover:bg-white/[0.05] cursor-pointer" : "hover:border-white/25"}`}
                data-testid={`nds-cap-${cap.id}`}
              >
                {renderCapContents(cap, i, clickable)}
              </Tag>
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

function renderCapContents(cap, i, showArrow) {
  return (
    <>
      <div className="min-w-0 flex items-center gap-3">
        <div className="font-mono text-[0.7rem] tracking-[0.18em] text-nex-muted uppercase w-10 shrink-0">
          {String(i + 1).padStart(2, "0")}
        </div>
        <div className="min-w-0">
          <div className="text-nex-silver font-medium truncate">{cap.label}</div>
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <span
          className={`nds-pill ${TONE_CLASS[cap.tone] || "nds-pill--dim"}`}
          style={{ padding: "4px 10px", fontSize: "0.6rem" }}
          data-testid={`nds-cap-status-${cap.id}`}
        >
          {cap.status}
        </span>
        {showArrow && <ArrowUpRight className="w-3.5 h-3.5 text-nex-muted" />}
      </div>
    </>
  );
}

function EditableCapTile({ cap, i, editTarget }) {
  const { openQuickEdit, openInWorkbench } = useNdsEditor();
  const clickHandlers = useSingleOrDoubleClick({
    onSingle: () => openQuickEdit(editTarget),
    onDouble: () => openInWorkbench(editTarget),
    enabled: true,
  });
  return (
    <div
      {...clickHandlers}
      data-testid={`nds-cap-${cap.id}`}
      data-editable="true"
      className="nds-card-dark p-4 flex items-center justify-between gap-3 cursor-pointer hover:ring-2 hover:ring-nex-gold/50 hover:bg-white/[0.05] transition-all duration-200"
    >
      {renderCapContents(cap, i, true)}
    </div>
  );
}
