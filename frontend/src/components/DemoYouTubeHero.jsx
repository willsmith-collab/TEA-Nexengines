import React, { useRef, useState } from "react";
import { Volume2, VolumeX } from "lucide-react";

/**
 * Flow Engine 90-second walkthrough — shown at the top of the /demo page
 * when the Flow Engine tab is active. Autoplays muted + loops. Native <video>
 * controls are exposed so a prospect can scrub, pause, or fullscreen the clip.
 * The file lives on Cloudflare-fronted asset storage; existing immutable
 * cache headers on /api/tutorials no longer apply here — this is a static
 * asset URL served directly by S3 + CloudFront.
 */
const FLOW_DEMO_VIDEO = "https://customer-assets-gfyr7b9c.emergentagent.net/job_flow-enterprise-1/artifacts/0ob629i7_90%20SEC%20flow%20engine%20Demo.mp4";

const DemoYouTubeHero = () => {
  const videoRef = useRef(null);
  const [muted, setMuted] = useState(true);

  const toggleMute = () => {
    const v = videoRef.current;
    if (!v) return;
    const next = !muted;
    v.muted = next;
    if (!next) v.play().catch(() => {});
    setMuted(next);
  };

  return (
    <div
      data-testid="demo-youtube-hero"
      className="card-industrial corner-tick p-4 relative overflow-hidden scanline mb-10"
    >
      <div className="flex items-center justify-between mb-4">
        <span className="mono-label">// FLOW_ENGINE_DEMO</span>
        <span className="flex items-center gap-2 mono-body text-[11px]">
          <span className="w-1.5 h-1.5 rounded-full bg-nex-gold animate-pulse-gold" />
          90-SEC WALKTHROUGH
        </span>
      </div>

      <div className="relative aspect-video w-full overflow-hidden bg-black">
        <video
          ref={videoRef}
          data-testid="demo-flow-video-player"
          src={FLOW_DEMO_VIDEO}
          poster="/nex-mark.png"
          autoPlay
          muted
          loop
          playsInline
          preload="auto"
          controls
          className="w-full h-full object-contain"
        />

        <button
          type="button"
          onClick={toggleMute}
          data-testid="demo-flow-video-mute-toggle"
          aria-label={muted ? "Unmute Flow Engine demo" : "Mute Flow Engine demo"}
          aria-pressed={!muted}
          className="absolute bottom-16 right-3 flex items-center gap-1.5 px-2.5 py-1.5 bg-black/70 hover:bg-black/90 border border-nex-gold/50 hover:border-nex-gold text-nex-gold transition-all backdrop-blur-sm group z-10"
        >
          {muted
            ? <VolumeX size={13} className="group-hover:scale-110 transition-transform" />
            : <Volume2 size={13} className="group-hover:scale-110 transition-transform" />}
          <span className="mono-body text-[9px] tracking-[0.2em] uppercase font-bold">
            {muted ? "Tap for sound" : "Sound on"}
          </span>
        </button>
      </div>

      <div className="metal-divider my-4" />
      <p className="mono-body text-[11px] leading-relaxed text-nex-chrome">
        &gt; <span className="text-nex-gold">Watch the Flow Engine live</span> · 90 seconds inside the exact operating system NEX deploys — then touch it yourself below.
      </p>
    </div>
  );
};

export default DemoYouTubeHero;
