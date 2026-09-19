import React, { useState } from "react";
import { ChevronRight } from "lucide-react";
import { useNexOs } from "@/lib/nexOs";
import { useLabel, Section } from "@/lib/dynamicEngine";
import StepCoachingModal from "./StepCoachingModal";

/**
 * Tier 2 — Trademark 10-Step Revenue Flow (2×5 grid on desktop).
 * Every card is clickable → opens <StepCoachingModal> with coaching
 * content on top and live records below.
 */
export default function TenStepRevenueFlow() {
  const { currentVertical } = useNexOs();
  const kicker = useLabel("nds.steps.kicker", "// 10-STEP REVENUE FLOW · UNIVERSAL LIFECYCLE");
  const heading = useLabel("nds.steps.heading", "Every dollar. Every step. Every vertical.");
  const [openStep, setOpenStep] = useState(null);

  const steps = currentVertical?.steps || [];

  return (
    <section data-testid="nds-ten-step" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">{kicker}</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">
          {heading}
        </h2>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
        {steps.map((step) => (
          <Section scope="nds_step" id={step.id} key={step.id}>
            <button
              type="button"
              className="nds-step w-full text-left"
              data-testid={`nds-step-${step.id}`}
              onClick={() => setOpenStep(step)}
            >
              <span className="nds-step__bar" />
              <span className="nds-step__num">STEP {step.id}</span>
              <div className="font-mono text-[0.65rem] tracking-[0.22em] text-nex-navy/50 uppercase mb-3">
                {step.id}
              </div>
              <div className="font-serif text-[1.05rem] leading-snug font-semibold pr-8">
                {step.title}
              </div>
              <div className="mt-5 flex items-center gap-2 text-nex-navy/70">
                <span className="nds-pill nds-pill--live" style={{ padding: "3px 8px", fontSize: "0.6rem" }} data-testid={`nds-step-badge-${step.id}`}>
                  {step.status_badge || `Open · Score ${step.score || 10}`}
                </span>
                <ChevronRight className="w-4 h-4 ml-auto text-nex-navy/40 group-hover:text-nex-navy" />
              </div>
            </button>
          </Section>
        ))}
        {steps.length === 0 && (
          <div className="col-span-5 nds-card p-8 text-center font-mono text-sm text-nex-navy" data-testid="nds-steps-empty">
            Loading steps…
          </div>
        )}
      </div>

      {openStep && (
        <StepCoachingModal
          step={openStep}
          verticalId={currentVertical?.id}
          onClose={() => setOpenStep(null)}
        />
      )}
    </section>
  );
}
