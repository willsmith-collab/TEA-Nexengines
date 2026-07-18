import React, { useMemo, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import axios from "axios";
import { toast } from "sonner";
import { ArrowLeft, ArrowRight, CheckCircle2, Sparkles, Loader2 } from "lucide-react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const INDUSTRIES = [
  "Trades / Construction / HVAC",
  "Logistics / Field Service",
  "Hospitality / Restaurant",
  "Clinic / Medical / Wellness",
  "Retail / E-commerce",
  "B2B / Wholesale",
  "Professional Services / Consulting",
  "Other",
];

const TEAM_SIZES = ["Solo (1)", "Small (2-5)", "Medium (6-20)", "Growing (21-50)", "Established (50+)"];

const TIMELINES = ["ASAP (this month)", "1-3 months", "3-6 months", "Just exploring"];

const BUDGET_TIERS = [
  "Tier 1 · Single-Problem Fix ($3.5K–$5K)",
  "Tier 2 · Core Ecosystem ($8.5K–$12K)",
  "Not sure yet — recommend for me",
];

const STEPS = [
  { key: "business", label: "Business" },
  { key: "friction", label: "Friction" },
  { key: "timing", label: "Timing" },
  { key: "contact", label: "Contact" },
];

const initial = {
  business_name: "",
  industry: "",
  team_size: "",
  bottleneck: "",
  current_tools: "",
  revenue_impact: "",
  timeline: "",
  budget_tier: "",
  full_name: "",
  email: "",
  phone: "",
};

const stepVariants = {
  enter: { opacity: 0, x: 40 },
  center: { opacity: 1, x: 0, transition: { duration: 0.45, ease: [0.19, 1, 0.22, 1] } },
  exit: { opacity: 0, x: -40, transition: { duration: 0.3 } },
};

const FrictionAudit = () => {
  const [step, setStep] = useState(0);
  const [form, setForm] = useState(initial);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);

  const update = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const setValue = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const canAdvance = useMemo(() => {
    if (step === 0) return form.business_name.trim() && form.industry && form.team_size;
    if (step === 1) return form.bottleneck.trim().length >= 10;
    if (step === 2) return form.timeline;
    if (step === 3) return form.full_name.trim() && /.+@.+\..+/.test(form.email);
    return false;
  }, [step, form]);

  const next = () => setStep((s) => Math.min(s + 1, STEPS.length - 1));
  const back = () => setStep((s) => Math.max(s - 1, 0));

  const submit = async () => {
    setSubmitting(true);
    try {
      const { data } = await axios.post(`${API}/friction-audit`, form);
      setResult(data);
      toast.success("Friction audit received. Check your email.");
    } catch (err) {
      const raw = err?.response?.data?.detail;
      const detail = Array.isArray(raw)
        ? raw.map((e) => e.msg || JSON.stringify(e)).join(" · ")
        : raw || err.message || "Submission failed";
      toast.error(String(detail));
    } finally {
      setSubmitting(false);
    }
  };

  const restart = () => {
    setForm(initial);
    setResult(null);
    setStep(0);
  };

  // ---- RESULT SCREEN ----
  if (result) {
    return (
      <section id="friction-audit" data-testid="friction-audit-section" className="relative py-28 lg:py-36 bg-[#0A0F1C]">
        <div className="max-w-3xl mx-auto px-6">
          <motion.div
            initial={{ opacity: 0, y: 30 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            className="card-industrial corner-tick p-10 md:p-14 text-center"
          >
            <CheckCircle2 size={40} className="text-nex-gold mx-auto mb-6" />
            <div className="mono-label mb-3">// PRELIMINARY FRICTION REPORT</div>
            <h2 className="serif-head text-3xl md:text-5xl mb-6">Your engine has been matched.</h2>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-5 my-10">
              <div className="border border-nex-gold/50 p-6 bg-nex-gold/5">
                <div className="mono-label mb-2">Recommended Engine</div>
                <div className="serif-head text-3xl gold-text">{result.engine_recommendation}</div>
              </div>
              <div className="border border-white/10 p-6">
                <div className="mono-label mb-2">Friction Score</div>
                <div className="serif-head text-3xl text-nex-silver">
                  {result.friction_score}<span className="text-nex-chrome text-xl">/100</span>
                </div>
              </div>
            </div>

            <p className="text-nex-chrome leading-relaxed mb-3">
              A NEX Operational Architect will reach out to <span className="text-nex-silver">{form.email}</span> within one business day to schedule your 48-hour prototype call.
            </p>
            {result.email_sent && (
              <p className="mono-body text-[11px] mb-8">✓ Confirmation email sent to your inbox.</p>
            )}

            <button
              onClick={restart}
              data-testid="restart-audit-btn"
              className="tick-btn-secondary mx-auto"
            >
              Submit another audit
            </button>
          </motion.div>
        </div>
      </section>
    );
  }

  // ---- MULTI-STEP FORM ----
  return (
    <section id="friction-audit" data-testid="friction-audit-section" className="relative py-28 lg:py-36 bg-[#0A0F1C]">
      <div className="max-w-5xl mx-auto px-6">
        <div className="text-center max-w-2xl mx-auto mb-14">
          <div className="flex items-center justify-center gap-4 mb-6">
            <div className="h-px w-8 bg-nex-gold" />
            <span className="mono-label">// The Friction Audit · 90 seconds</span>
            <div className="h-px w-8 bg-nex-gold" />
          </div>
          <h2 className="serif-head text-4xl md:text-6xl mb-6">
            What is your team <span className="italic text-nex-gold">screwing up on paper?</span>
          </h2>
          <p className="text-nex-chrome text-lg leading-relaxed">
            Answer four short questions. We'll match you to an engine and generate a preliminary friction report on the spot.
          </p>
        </div>

        {/* Step indicator */}
        <div className="flex items-center justify-center gap-2 md:gap-4 mb-10">
          {STEPS.map((s, i) => (
            <div key={s.key} className="flex items-center">
              <div
                data-testid={`step-indicator-${i}`}
                className={`flex items-center gap-2 px-3 md:px-4 py-2 border transition-colors ${
                  i === step
                    ? "border-nex-gold text-nex-gold bg-nex-gold/5"
                    : i < step
                    ? "border-nex-gold/40 text-nex-chrome"
                    : "border-white/10 text-nex-muted"
                }`}
              >
                <span className="mono-body text-[10px] font-bold">0{i + 1}</span>
                <span className="mono-body text-[10px] uppercase tracking-widest hidden md:inline">{s.label}</span>
              </div>
              {i < STEPS.length - 1 && <div className="w-4 md:w-8 h-px bg-white/10 mx-1" />}
            </div>
          ))}
        </div>

        {/* Form card */}
        <div className="card-industrial corner-tick p-6 md:p-12 relative overflow-hidden">
          <div className="min-h-[380px]">
            <AnimatePresence mode="wait">
              {step === 0 && (
                <motion.div key="s0" variants={stepVariants} initial="enter" animate="center" exit="exit" className="space-y-6">
                  <div>
                    <label className="mono-label block mb-3">01 · Business Name</label>
                    <input
                      data-testid="input-business-name"
                      type="text"
                      value={form.business_name}
                      onChange={update("business_name")}
                      placeholder="e.g. Wired SC"
                      className="input-industrial"
                    />
                  </div>

                  <div>
                    <label className="mono-label block mb-3">02 · Industry</label>
                    <div className="grid sm:grid-cols-2 gap-2">
                      {INDUSTRIES.map((ind) => (
                        <button
                          key={ind}
                          type="button"
                          data-testid={`industry-${ind.split(" ")[0].toLowerCase()}`}
                          onClick={() => setValue("industry", ind)}
                          className={`text-left px-4 py-3 text-sm border transition-colors ${
                            form.industry === ind
                              ? "border-nex-gold bg-nex-gold/10 text-nex-gold"
                              : "border-white/10 text-nex-silver hover:border-white/30"
                          }`}
                        >
                          {ind}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div>
                    <label className="mono-label block mb-3">03 · Team Size</label>
                    <div className="flex flex-wrap gap-2">
                      {TEAM_SIZES.map((ts) => (
                        <button
                          key={ts}
                          type="button"
                          data-testid={`team-${ts.split(" ")[0].toLowerCase()}`}
                          onClick={() => setValue("team_size", ts)}
                          className={`px-4 py-2 text-sm border transition-colors ${
                            form.team_size === ts
                              ? "border-nex-gold text-nex-gold bg-nex-gold/10"
                              : "border-white/10 text-nex-silver hover:border-white/30"
                          }`}
                        >
                          {ts}
                        </button>
                      ))}
                    </div>
                  </div>
                </motion.div>
              )}

              {step === 1 && (
                <motion.div key="s1" variants={stepVariants} initial="enter" animate="center" exit="exit" className="space-y-6">
                  <div>
                    <label className="mono-label block mb-3">01 · The Bottleneck</label>
                    <p className="text-nex-chrome text-sm mb-3">
                      In one paragraph — what's the <em>one thing</em> your team keeps screwing up on paper, in text messages, or across spreadsheets?
                    </p>
                    <textarea
                      data-testid="input-bottleneck"
                      value={form.bottleneck}
                      onChange={update("bottleneck")}
                      rows={5}
                      placeholder="Example: our field techs text photos of what they pulled from the truck, someone in the shop retypes it into a spreadsheet, and by end of week we're always short on copper..."
                      className="input-industrial resize-none"
                    />
                    <div className="mono-body text-[10px] mt-2">
                      {form.bottleneck.length < 10 ? `${10 - form.bottleneck.length} more chars to unlock next step` : "✓ ready"}
                    </div>
                  </div>

                  <div>
                    <label className="mono-label block mb-3">02 · What are you using now? (optional)</label>
                    <input
                      data-testid="input-current-tools"
                      type="text"
                      value={form.current_tools}
                      onChange={update("current_tools")}
                      placeholder="paper, Excel, group texts, QuickBooks, Trello..."
                      className="input-industrial"
                    />
                  </div>

                  <div>
                    <label className="mono-label block mb-3">03 · Roughly, what does it cost you? (optional)</label>
                    <input
                      data-testid="input-revenue-impact"
                      type="text"
                      value={form.revenue_impact}
                      onChange={update("revenue_impact")}
                      placeholder="e.g. ~$800/wk in duplicate orders · 5hrs/wk admin time · lost 2 clients last quarter"
                      className="input-industrial"
                    />
                  </div>
                </motion.div>
              )}

              {step === 2 && (
                <motion.div key="s2" variants={stepVariants} initial="enter" animate="center" exit="exit" className="space-y-6">
                  <div>
                    <label className="mono-label block mb-3">01 · When do you want this solved?</label>
                    <div className="grid sm:grid-cols-2 gap-2">
                      {TIMELINES.map((tl) => (
                        <button
                          key={tl}
                          type="button"
                          data-testid={`timeline-${tl.split(" ")[0].toLowerCase().replace(/[^a-z0-9]/g, "")}`}
                          onClick={() => setValue("timeline", tl)}
                          className={`text-left px-4 py-3 text-sm border transition-colors ${
                            form.timeline === tl
                              ? "border-nex-gold text-nex-gold bg-nex-gold/10"
                              : "border-white/10 text-nex-silver hover:border-white/30"
                          }`}
                        >
                          {tl}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div>
                    <label className="mono-label block mb-3">02 · Budget Tier (optional — helps us route)</label>
                    <div className="space-y-2">
                      {BUDGET_TIERS.map((bt) => (
                        <button
                          key={bt}
                          type="button"
                          data-testid={`budget-${bt.split(" ")[1]?.toLowerCase() || "unsure"}`}
                          onClick={() => setValue("budget_tier", bt)}
                          className={`w-full text-left px-4 py-3 text-sm border transition-colors ${
                            form.budget_tier === bt
                              ? "border-nex-gold text-nex-gold bg-nex-gold/10"
                              : "border-white/10 text-nex-silver hover:border-white/30"
                          }`}
                        >
                          {bt}
                        </button>
                      ))}
                    </div>
                  </div>
                </motion.div>
              )}

              {step === 3 && (
                <motion.div key="s3" variants={stepVariants} initial="enter" animate="center" exit="exit" className="space-y-6">
                  <div className="grid sm:grid-cols-2 gap-4">
                    <div>
                      <label className="mono-label block mb-3">01 · Full Name</label>
                      <input
                        data-testid="input-full-name"
                        type="text"
                        value={form.full_name}
                        onChange={update("full_name")}
                        placeholder="e.g. William O. Smith"
                        className="input-industrial"
                      />
                    </div>
                    <div>
                      <label className="mono-label block mb-3">02 · Phone (optional)</label>
                      <input
                        data-testid="input-phone"
                        type="tel"
                        value={form.phone}
                        onChange={update("phone")}
                        placeholder="+1 555 000 0000"
                        className="input-industrial"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="mono-label block mb-3">03 · Business Email</label>
                    <input
                      data-testid="input-email"
                      type="email"
                      value={form.email}
                      onChange={update("email")}
                      placeholder="you@yourbusiness.com"
                      className="input-industrial"
                    />
                  </div>
                  <div className="mono-body text-[11px] leading-relaxed border-l-2 border-nex-gold/40 pl-4">
                    &gt; By submitting, you agree to receive one email from NEX confirming your audit. We don't spam. We don't sell your data. We build engines.
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          {/* Nav */}
          <div className="flex items-center justify-between mt-10 pt-8 border-t border-white/10">
            <button
              onClick={back}
              disabled={step === 0 || submitting}
              data-testid="audit-back-btn"
              className="tick-btn-secondary disabled:opacity-30 disabled:pointer-events-none"
            >
              <ArrowLeft size={14} /> Back
            </button>

            {step < STEPS.length - 1 ? (
              <button
                onClick={next}
                disabled={!canAdvance}
                data-testid="audit-next-btn"
                className="tick-btn-primary disabled:opacity-40 disabled:pointer-events-none"
              >
                Next Step <ArrowRight size={16} />
              </button>
            ) : (
              <button
                onClick={submit}
                disabled={!canAdvance || submitting}
                data-testid="audit-submit-btn"
                className="tick-btn-primary disabled:opacity-40 disabled:pointer-events-none"
              >
                {submitting ? (
                  <>
                    <Loader2 size={16} className="animate-spin" /> Submitting...
                  </>
                ) : (
                  <>
                    Generate My Report <Sparkles size={16} />
                  </>
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
};

export default FrictionAudit;
