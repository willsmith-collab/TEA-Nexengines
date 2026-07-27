import React, { useRef, useState } from "react";
import { Play } from "lucide-react";
import { NEX_INTRO_VIDEO } from "@/lib/assets";

/**
 * Left-side hero card containing the 30-second NEX intro commercial.
 * Matches the visual language of the NEX_CORE_STATUS card on the right:
 * corner ticks, industrial background, mono label header.
 * Click-to-play with a custom overlay play button — no autoplay.
 */
const HeroVideoCard = () => {
  const videoRef = useRef(null);
  const [playing, setPlaying] = useState(false);

  const handlePlay = async () => {
    if (!videoRef.current) return;
    const v = videoRef.current;
    // Ensure metadata is loaded before attempting play (fixes NotSupportedError
    // when user clicks before the browser starts fetching)
    if (v.readyState < 2) {
      try { v.load(); } catch (_) {}
    }
    try {
      await v.play();
      setPlaying(true);
    } catch (err) {
      // Autoplay/policy failure — fall back to native controls so user can retry
      v.controls = true;
      setPlaying(true);
    }
  };

  return (
    <div
      data-testid="hero-video-card"
      className="card-industrial corner-tick p-4 relative overflow-hidden scanline"
    >
      <div className="flex items-center justify-between mb-4">
        <span className="mono-label">// NEX_INTRO</span>
        <span className="flex items-center gap-2 mono-body text-[11px]">
          <span className="w-1.5 h-1.5 rounded-full bg-nex-gold animate-pulse-gold" />
          30 SEC
        </span>
      </div>

      <div className="relative aspect-[3/4] w-full overflow-hidden bg-black">
        <video
          ref={videoRef}
          data-testid="hero-video-player"
          preload="auto"
          playsInline
          controls={playing}
          className="w-full h-full object-cover"
          onEnded={() => setPlaying(false)}
        >
          <source src={NEX_INTRO_VIDEO} type="video/mp4" />
        </video>
        {!playing && (
          <button
            data-testid="hero-video-play"
            onClick={handlePlay}
            aria-label="Play NEX intro video"
            className="absolute inset-0 flex items-center justify-center bg-black/40 hover:bg-black/25 transition-colors group"
          >
            <span className="flex items-center justify-center w-20 h-20 rounded-full bg-nex-gold/95 text-[#0B0F19] shadow-[0_0_30px_rgba(212,175,55,0.6)] group-hover:scale-110 transition-transform">
              <Play size={32} fill="currentColor" className="translate-x-0.5" />
            </span>
          </button>
        )}
      </div>

      <div className="metal-divider my-4" />
      <p className="mono-body text-[11px] leading-relaxed text-nex-chrome">
        &gt; <span className="text-nex-gold">Meet the engine</span> · a 30-second look at what NEX deploys for your business.
      </p>
    </div>
  );
};

export default HeroVideoCard;
