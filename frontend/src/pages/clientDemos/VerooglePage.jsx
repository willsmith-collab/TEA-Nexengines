/**
 * VerooglePage (`/demos/veroogle`)
 *
 * First client-specific selling demo. Phase 1 (cards T1010cr → T1040cr)
 * is fully interactive against mocked merchant-services data. Phases
 * 2-5 render as compact "listening" stubs so the client sees the full
 * NEXENGINES platform roadmap without us faking logic we haven't built.
 *
 * All actions are sandboxed via the parent <DemoModeProvider> — nothing
 * writes to the DB. Native card IDs (T1010cr → T6200cr) are preserved
 * exactly as spec'd in AGENT DIRECTIVE: CLIENT DEMO SCOPE.
 */
import React, { useMemo, useState } from "react";
import AccordionSection from "@/components/nds/AccordionSection";
import { DemoModeProvider } from "@/lib/demoMode";
import { GuidedTourProvider } from "@/lib/guidedTour";
import LeadScrapingCard from "@/components/clientDemo/LeadScrapingCard";
import LeadScoringCard from "@/components/clientDemo/LeadScoringCard";
import LeadPipelineCard from "@/components/clientDemo/LeadPipelineCard";
import StatementAnalyzerCard from "@/components/clientDemo/StatementAnalyzerCard";
import PhaseStubCard from "@/components/clientDemo/PhaseStubCard";
import VerooglMetricsBar from "@/components/clientDemo/VerooglMetricsBar";
import TourControlStrip from "@/components/clientDemo/tour/TourControlStrip";
import TourOverlay from "@/components/clientDemo/tour/TourOverlay";
import { VEROOGLE_TOUR_SCRIPT } from "@/components/clientDemo/tour/verooglTourScript";
import { scoreLead, tierOf } from "@/components/clientDemo/scoring";
import {
  FileText, ShieldCheck, FileSignature, Scale,
  BarChart3, Siren, AlertTriangle, Layers,
  Landmark, Wallet, PackageSearch, Globe,
  Code2, Zap, LifeBuoy, HeartHandshake,
} from "lucide-react";

const PHASE_STUBS = {
  phase2: [
    { id: "T2500cr", title: "Dynamic Intake",                        hint: "Custom merchant application & owner profile capture", Icon: FileText },
    { id: "T2220cr", title: "Document Vault",                        hint: "Encrypted doc repository + Google Drive mirror",      Icon: ShieldCheck },
    { id: "T2300cr", title: "Automated KYB / KYC Verification",      hint: "Background, TIN, OFAC, SOS",                          Icon: FileSignature },
    { id: "T2400cr", title: "Automated Underwriting & Risk Scoring", hint: "Custom underwriting rules + limit setting",           Icon: Scale },
  ],
  phase3: [
    { id: "T3100cr", title: "MID Monitoring & Volume Tracking",      hint: "Volume caps + velocity limits",                       Icon: BarChart3 },
    { id: "T3200cr", title: "Fraud Scoring & Anomaly Alerts",        hint: "Early alert triggers + anomaly detection",            Icon: Siren },
    { id: "T3300cr", title: "Chargeback & Dispute Hub",              hint: "Ethoca / RDR alerts + auto representment",            Icon: AlertTriangle },
    { id: "T4100cr", title: "Multi-Tier Residual Engine",            hint: "Multi-ISO agent splits + payout logic",               Icon: Layers },
  ],
  phase4: [
    { id: "T4200cr", title: "Processor Reconciliation & Auditing",   hint: "Buy-rate vs clearing report reconciliation",          Icon: Landmark },
    { id: "T4300cr", title: "Automated Payouts & Commission Reports",hint: "ACH staging + agent statement views",                 Icon: Wallet },
    { id: "T5100cr", title: "Terminal Management & Deployment",      hint: "POS hardware inventory + shipping",                   Icon: PackageSearch },
    { id: "T5200cr", title: "Gateway & MID-Routing Integration",     hint: "Multi-MID load balancing + routing",                  Icon: Globe },
  ],
  phase5: [
    { id: "T5300cr", title: "Developer API & Webhooks",              hint: "API keys + custom event triggers",                    Icon: Code2 },
    { id: "T4480cr", title: "Workflow Logic",                        hint: "Event-driven when-then automation engine",            Icon: Zap },
    { id: "T6100cr", title: "Merchant Success & Churn Warning",      hint: "Volume drop detection + retention triggers",          Icon: LifeBuoy },
    { id: "T6200cr", title: "Operations Support & AI Ticketing",     hint: "Support dashboard + AI troubleshooting",              Icon: HeartHandshake },
  ],
};

const PHASE_META = [
  { id: "phase1_veroogle", kicker: "// PHASE 1 · ACTIVE",      title: "Lead Intelligence & Acquisition" },
  { id: "phase2_veroogle", kicker: "// PHASE 2 · LISTENING",   title: "Onboarding & Merchant Verification" },
  { id: "phase3_veroogle", kicker: "// PHASE 3 · LISTENING",   title: "Portfolio Risk & Dispute Operations" },
  { id: "phase4_veroogle", kicker: "// PHASE 4 · LISTENING",   title: "Financial Accounting & Terminal Logistics" },
  { id: "phase5_veroogle", kicker: "// PHASE 5 · LISTENING",   title: "Automation, Analytics & AI Support" },
];

let _idSeed = 0;
const nextId = () => `l${Date.now()}_${++_idSeed}`;

export default function VerooglePage() {
  // Cross-card state: Card 1 pushes to Card 2's scoring pool, which
  // then feeds Card 3's pipeline. All lives in-memory for the demo.
  const [scoringPool, setScoringPool] = useState([]);
  const [pipeline, setPipeline] = useState([]);
  // T1020cr weights lifted up so the MetricsBar hot-count stays in
  // sync as the operator tweaks sliders.
  const [weights, setWeights] = useState({ volume: 50, risk: 20, recency: 30 });

  const pushToScoring = (lead) => {
    const id = nextId();
    setScoringPool((prev) => prev.find((p) => p.name === lead.name) ? prev : [...prev, { ...lead, id }]);
  };

  const pushToPipeline = (lead) => {
    setPipeline((prev) => prev.find((p) => p.name === lead.name)
      ? prev
      : [...prev, { ...lead, id: lead.id || nextId(), stage: "scraped" }]);
  };

  const hotCount = useMemo(
    () => scoringPool.filter((l) => tierOf(scoreLead(l, weights)) === "hot").length,
    [scoringPool, weights]
  );

  return (
    <DemoModeProvider value>
      <GuidedTourProvider script={VEROOGLE_TOUR_SCRIPT}>
        <TourControlStrip />
        <div className="veroogle-scope flex flex-col gap-6" data-testid="veroogle-canvas">
        {/* Scoped CSS matching the Nexengines Platform Demo chrome — same
            glass-card, same hover glow, same gradient-emerald highlight,
            same custom scrollbar. */}
        <style>{`
          .veroogle-scope .glass-card {
            background: rgba(17, 26, 46, 0.75);
            backdrop-filter: blur(12px);
            border: 1px solid rgba(255, 255, 255, 0.08);
            box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
          }
          .veroogle-scope .glass-card:hover {
            border-color: rgba(59, 130, 246, 0.4);
            box-shadow: 0 12px 40px 0 rgba(6, 182, 212, 0.15);
          }
          .veroogle-scope .gradient-emerald {
            background: linear-gradient(135deg, #34d399 0%, #10b981 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
          }
          .veroogle-scope ::-webkit-scrollbar { width: 6px; height: 6px; }
          .veroogle-scope ::-webkit-scrollbar-track { background: #0c1322; }
          .veroogle-scope ::-webkit-scrollbar-thumb { background: #233352; border-radius: 3px; }
          .veroogle-scope ::-webkit-scrollbar-thumb:hover { background: #3b82f6; }
        `}</style>

        {/* Metric Savings Bar — reactive to Phase 1 activity */}
        <VerooglMetricsBar
          scoringPool={scoringPool}
          pipeline={pipeline}
          hotCount={hotCount}
        />

        {/* Phase 1 — the active build target */}
        <AccordionSection
          id={PHASE_META[0].id}
          kicker={PHASE_META[0].kicker}
          title={PHASE_META[0].title}
        >
          <div className="flex flex-col gap-5">
            <LeadScrapingCard onPushToScoring={pushToScoring} />
            <LeadScoringCard
              scoringPool={scoringPool}
              onPushToPipeline={pushToPipeline}
              onWeightsChange={setWeights}
            />
            <LeadPipelineCard pipeline={pipeline} setPipeline={setPipeline} />
            <StatementAnalyzerCard />
          </div>
        </AccordionSection>

        {/* Phases 2-5 — compact "listening" stubs */}
        {PHASE_META.slice(1).map((p, i) => {
          const stubs = PHASE_STUBS[`phase${i + 2}`];
          return (
            <AccordionSection
              key={p.id}
              id={p.id}
              kicker={p.kicker}
              title={p.title}
              defaultOpen={false}
            >
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {stubs.map((s) => <PhaseStubCard key={s.id} {...s} />)}
              </div>
            </AccordionSection>
          );
        })}
      </div>
        <TourOverlay />
      </GuidedTourProvider>
    </DemoModeProvider>
  );
}
