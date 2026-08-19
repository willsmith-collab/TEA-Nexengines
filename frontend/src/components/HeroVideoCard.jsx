import React from "react";
import { NEX_INTRO_VIDEO } from "@/lib/assets";

/**
 * Middle-column hero card: 30-second NEX brand loop.
 * Auto-plays muted + loops continuously so the hero always feels alive —
 * no click needed. Keeps the industrial card frame (corner ticks, mono
 * label, live indicator) so it holds the 3-column layout established
 * by Hero.jsx.
 */
const HeroVideoCard = () => {
  return (
    <div
      data-testid="hero-video-card"
      className="card-industrial corner-tick p-4 relative overflow-hidden scanline"
    >
      <div className="flex items-center justify-between mb-4">
        <span className="mono-label">// NEX_INTRO</span>
        <span className="flex items-center gap-2 mono-body text-[11px]">
          <span className="w-1.5 h-1.5 rounded-full bg-nex-gold animate-pulse-gold" />
          LIVE LOOP
        </span>
      </div>

      <div className="relative aspect-video w-full overflow-hidden bg-black">
        <video
          data-testid="hero-video-player"
          src={NEX_INTRO_VIDEO}
          autoPlay
          muted
          loop
          playsInline
          preload="auto"
          className="w-full h-full object-cover"
        />
      </div>

      <div className="metal-divider my-4" />
      <p className="mono-body text-[11px] leading-relaxed text-nex-chrome">
        &gt; <span className="text-nex-gold">Meet the engine</span> · a 30-second look at what NEX deploys for your business.
      </p>
    </div>
  );
};

export default HeroVideoCard;
