import React, { useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import { motion } from "framer-motion";
import { Truck, CalendarCheck2, LineChart } from "lucide-react";
import LiveDemo from "@/components/LiveDemo";
import BookingDemo from "@/components/BookingDemo";
import CapitalDemo from "@/components/CapitalDemo";
import DemoYouTubeHero from "@/components/DemoYouTubeHero";
import PageCTA from "@/components/PageCTA";

const TABS = [
  { id: "flow", label: "Flow Engine", industries: "Trades · Logistics · Construction", icon: Truck },
  { id: "booking", label: "Booking Engine", industries: "Service · Hospitality · Clinics", icon: CalendarCheck2 },
  { id: "capital", label: "Capital Engine", industries: "Retail · B2B · Wholesale", icon: LineChart },
];

const DemoPage = () => {
  const [sp, setSp] = useSearchParams();
  const active = TABS.find((t) => t.id === sp.get("engine"))?.id || "flow";

  const setActive = (id) => {
    setSp({ engine: id });
    window.scrollTo({ top: 0, behavior: "instant" });
  };

  useEffect(() => {
    if (!sp.get("engine")) setSp({ engine: "flow" }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="pt-24 pb-4">
      {/* Header + tabs */}
      <section className="max-w-[1400px] mx-auto px-6 lg:px-10 pt-8 pb-6">
        <div className="flex items-center gap-4 mb-6">
          <div className="h-px w-8 bg-nex-gold" />
          <span className="mono-label">// Live Engine Demos</span>
        </div>
        <h1 className="serif-head text-4xl md:text-6xl mb-5">
          Touch all three engines. <span className="italic text-nex-gold">Live.</span>
        </h1>
        <p className="text-nex-chrome text-lg max-w-2xl leading-relaxed mb-10">
          These are working demos on generic industry data. Your engine ships with your brand, your workflow, and your data — deployed in 14 days.
        </p>

        {active === "flow" && <DemoYouTubeHero />}

        <div className="flex flex-wrap gap-3 border-b border-white/10 pb-6">
          {TABS.map((t) => {
            const Icon = t.icon;
            const on = active === t.id;
            return (
              <button
                key={t.id}
                data-testid={`demo-tab-${t.id}`}
                onClick={() => setActive(t.id)}
                className={`flex items-center gap-3 px-5 py-3 border transition-all ${
                  on
                    ? "border-nex-gold bg-nex-gold/10 text-nex-gold"
                    : "border-white/10 text-nex-chrome hover:border-white/30 hover:text-nex-silver"
                }`}
              >
                <Icon size={16} />
                <div className="text-left">
                  <div className="text-sm font-semibold tracking-tight">{t.label}</div>
                  <div className="mono-body text-[10px] uppercase tracking-widest opacity-80">{t.industries}</div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Active demo */}
      <section className="max-w-[1400px] mx-auto px-6 lg:px-10 pb-4">
        <motion.div
          key={active}
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.45, ease: [0.19, 1, 0.22, 1] }}
        >
          {active === "flow" && <LiveDemo embedded />}
          {active === "booking" && <BookingDemo />}
          {active === "capital" && <CapitalDemo />}
        </motion.div>

        <p className="mono-body text-center mt-8 text-[12px] max-w-2xl mx-auto">
          &gt; Each engine ships with your brand colors, your data model, and your workflow — deployed on your infrastructure inside 14 days.
        </p>
      </section>

      <PageCTA
        heading={active === "flow" ? "Want a Flow Engine like this?" : active === "booking" ? "Want a Booking Engine like this?" : "Want a Capital Engine like this?"}
        sub="Answer four quick questions and we'll match you to the right engine plus a preliminary friction score — on the spot."
        secondary={{ to: "/pricing", label: "See Pricing" }}
      />
    </div>
  );
};

export default DemoPage;
