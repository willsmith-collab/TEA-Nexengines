import React from "react";
import { Play } from "lucide-react";
import WatchPlatformButton from "@/components/WatchPlatformButton";
import { ResidentWelcomeButton } from "@/components/ResidentWelcomeButton";

const GOLD = "#D4AF37";

/** Public homepage: the resident welcome (same narrated welcome partners play for referrals), next to the platform video. */
export default function WelcomeVideoSection() {
  return (
    <section data-testid="resident-welcome-section" className="py-16 md:py-20 border-y text-white bg-[#0A0612]" style={{ borderColor: `${GOLD}66` }}>
      <div className="max-w-7xl mx-auto px-6 sm:px-8 lg:px-12 grid lg:grid-cols-[1.1fr_1fr] gap-10 items-center">
        <div>
          <div className="font-mono text-[10px] tracking-[0.3em] uppercase mb-4 text-[#D4AF37]">Resident welcome · about 5 minutes</div>
          <h2 className="font-display text-3xl sm:text-4xl lg:text-5xl leading-tight font-bold">Thinking about joining? Start here.</h2>
          <p className="mt-4 text-white/70 text-base max-w-xl">The same narrated welcome our partners play for every new referral: what the program is, what it gives you, and exactly what we expect before you say yes.</p>
          <div className="mt-8 flex flex-wrap gap-4">
            <ResidentWelcomeButton label="Watch the resident welcome" testid="section-resident-welcome"
              className="group inline-flex items-center gap-2.5 px-8 py-4 rounded-full font-semibold tracking-tight text-base transition-transform shadow-lg hover:scale-[1.02] bg-[#D4AF37] text-[#0A0612]" />
            <WatchPlatformButton className="group inline-flex items-center gap-2.5 bg-transparent border border-[#D4AF37] text-[#D4AF37] hover:bg-[#D4AF37]/10 px-8 py-4 rounded-full font-semibold tracking-tight text-base transition-all hover:scale-[1.02] disabled:opacity-70" />
          </div>
        </div>
        <ResidentWelcomeButton testid="section-resident-welcome-poster"
          className="group relative aspect-video w-full rounded-2xl overflow-hidden border flex flex-col items-center justify-center gap-4 transition-transform hover:scale-[1.01]"
          style={{ borderColor: `${GOLD}55`, background: `radial-gradient(circle at 30% 20%, #1E6F7066, transparent 55%), radial-gradient(circle at 80% 90%, ${GOLD}40, transparent 50%), #0f0b18` }}>
          <span className="grid place-items-center h-20 w-20 rounded-full transition-transform group-hover:scale-110 bg-[#D4AF37] text-[#0A0612]"><Play className="h-8 w-8 fill-current ml-1" /></span>
          <span className="font-display text-2xl font-bold">Welcome to your reset</span>
          <span className="font-mono text-[10px] tracking-[0.25em] uppercase text-white/60">Narrated · turn your sound on</span>
        </ResidentWelcomeButton>
      </div>
    </section>
  );
}
