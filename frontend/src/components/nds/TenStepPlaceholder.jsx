import React from "react";

/** Tier 3: same 10-card layout as the Impact Flow, waiting for the owner's labels. */
export default function TenStepPlaceholder() {
  return (
    <section data-testid="ten-step-b" className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="nds-label-dim">// 10-STEP FLOW · TIER 3</div>
        <h2 className="text-nex-silver text-2xl md:text-3xl font-serif tracking-tight">Labels coming soon.</h2>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
        {Array.from({ length: 10 }, (_, i) => String(i + 1).padStart(2, "0")).map((n) => (
          <div key={n} className="nds-step w-full text-left opacity-70 cursor-default pointer-events-none" data-testid={`ten-step-b-${n}`}>
            <span className="nds-step__bar" />
            <span className="nds-step__num">STEP {n}</span>
            <div className="font-serif text-[1.05rem] leading-snug font-semibold pr-8 mt-6 text-nex-muted">Label coming</div>
            <div className="mt-4 font-mono text-[0.6rem] tracking-[0.12em] uppercase opacity-50">Waiting for your label</div>
          </div>
        ))}
      </div>
    </section>
  );
}
