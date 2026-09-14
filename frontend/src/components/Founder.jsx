import React from "react";
import { motion } from "framer-motion";
import { IMAGES } from "@/lib/assets";
import { Award, Hammer, GraduationCap, Recycle } from "lucide-react";

const Founder = () => {
  return (
    <section id="founder" data-testid="founder-section" className="relative py-28 lg:py-36 bg-[#0A0F1C]">
      <div className="w-full mx-auto px-6 md:px-10 lg:px-16 xl:px-24 2xl:px-32 grid lg:grid-cols-12 gap-10 items-start">
        {/* Image column */}
        <motion.div
          initial={{ opacity: 0, y: 30 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.7, ease: [0.19, 1, 0.22, 1] }}
          className="lg:col-span-5"
        >
          <div className="card-industrial corner-tick overflow-hidden relative">
            <img
              src={IMAGES.founder}
              alt="William O. Smith"
              className="w-full h-[560px] object-cover object-top"
              style={{ filter: "saturate(0.9) contrast(1.08) brightness(0.95)" }}
            />
            {/* Strong radial vignette — feathers the hard background-removal
                edges of the headshot into the dark surround so it reads as a
                studio-lit portrait instead of a floating cutout. */}
            <div
              className="absolute inset-0 pointer-events-none"
              style={{
                background:
                  "radial-gradient(ellipse 65% 75% at 50% 42%, transparent 0%, transparent 35%, rgba(10,15,28,0.55) 70%, rgba(10,15,28,0.95) 100%)",
              }}
            />
            {/* Additional bottom-heavy gradient to blend the name plate. */}
            <div className="absolute inset-0 bg-gradient-to-t from-[#0A0F1C] via-[#0A0F1C]/50 to-transparent pointer-events-none" />
            <div className="absolute inset-x-0 top-0 h-24 bg-gradient-to-b from-[#0A0F1C]/85 to-transparent pointer-events-none" />
            {/* Inner shadow to soften the card's frame edges against the portrait */}
            <div
              className="absolute inset-0 pointer-events-none"
              style={{ boxShadow: "inset 0 0 80px 20px rgba(10,15,28,0.85)" }}
            />
            {/* subtle gold corner accent */}
            <div className="absolute top-4 left-4 w-14 h-14 border-t border-l border-nex-gold/60" />
            <div className="absolute bottom-28 right-4 w-14 h-14 border-b border-r border-nex-gold/60" />
            <div className="absolute bottom-0 left-0 right-0 p-6">
              <div className="mono-label mb-2">// Founder & President</div>
              <div className="serif-head text-3xl text-nex-silver">William O. Smith</div>
              <div className="mono-body text-[11px] mt-1">
                LIFE LLC · Life Foundation
              </div>
            </div>
          </div>
        </motion.div>

        {/* Content column */}
        <motion.div
          initial={{ opacity: 0, y: 30 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.7, delay: 0.1, ease: [0.19, 1, 0.22, 1] }}
          className="lg:col-span-7"
        >
          <div className="flex items-center gap-4 mb-6">
            <div className="h-px w-8 bg-nex-gold" />
            <span className="mono-label">// The Architect</span>
          </div>

          <h2 className="serif-head text-4xl md:text-6xl mb-6">
            An <span className="italic text-nex-gold">Air Force mechanic</span> turned social entrepreneur — engineering business systems the same way he engineered aircraft.
          </h2>

          <p className="text-nex-chrome text-lg leading-relaxed mb-5">
            William O. Smith served in the United States Air Force as an aircraft mechanic, where precision, meticulous planning, and complex problem-solving were non-negotiable. Those disciplines became the operating system of everything he has built since.
          </p>

          <p className="text-nex-chrome text-lg leading-relaxed mb-5">
            In 2004, William founded a car dealership and <span className="text-nex-silver font-semibold">quadrupled its value in four years.</span> He later became a licensed mortgage broker, developing deep credit-underwriting expertise. Through Blue-Collar Fund and Management LLC, he secured federal grants and designed literacy programs that <span className="text-nex-silver font-semibold">empowered 450+ families</span> toward financial stability and homeownership.
          </p>

          <p className="text-nex-chrome text-lg leading-relaxed mb-8">
            Today, William leads the institutional expansion of the "Life Navigation" ecosystem — including the <span className="text-nex-silver">$4.5M Kingston/Hilton undertaking</span> — and directs the build-out of a 6-acre multi-service educational and vocational site. NEX is the digital infrastructure arm of this life's work.
          </p>

          {/* philosophy */}
          <div className="card-industrial p-6 mb-8">
            <div className="mono-label mb-3">// Operating Philosophy</div>
            <blockquote className="serif-head text-2xl italic text-nex-silver leading-snug">
              "True transformation occurs at the intersection of <span className="text-nex-gold">education, work, and divine guidance.</span>"
            </blockquote>
            <div className="grid grid-cols-3 gap-4 mt-6 pt-6 border-t border-white/10">
              {[
                { icon: Hammer, k: "Build" },
                { icon: GraduationCap, k: "Educate" },
                { icon: Recycle, k: "Recycle" },
              ].map(({ icon: Icon, k }) => (
                <div key={k} className="flex items-center gap-3">
                  <Icon size={16} className="text-nex-gold" />
                  <span className="serif-head text-lg text-nex-silver">{k}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
            {[
              ["USAF", "aircraft mechanic"],
              ["4x", "dealership value in 4 yrs"],
              ["450+", "families empowered"],
              ["$4.5M", "Kingston/Hilton project"],
              ["159", "bed capacity target"],
              ["6 acres", "Hwy 90 multi-service site"],
            ].map(([k, v], i) => (
              <div key={i} className="border border-white/10 p-4">
                <Award size={14} className="text-nex-gold mb-2" />
                <div className="serif-head text-xl text-nex-silver">{k}</div>
                <div className="mono-body text-[10px] mt-0.5">{v}</div>
              </div>
            ))}
          </div>
        </motion.div>
      </div>
    </section>
  );
};

export default Founder;
