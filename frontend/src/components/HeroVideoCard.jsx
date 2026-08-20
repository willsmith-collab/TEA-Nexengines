import React from "react";

/**
 * Middle-column hero card: 30-second NEX brand loop, embedded from YouTube.
 * Background-style embed — auto-plays, muted, loops forever, no chrome.
 * YouTube's global CDN handles delivery so first-frame is near-instant.
 */
const YT_ID = "ZteeLN_ddpI";
const YT_EMBED_URL =
  `https://www.youtube.com/embed/${YT_ID}` +
  `?autoplay=1` +
  `&mute=1` +
  `&loop=1` +
  `&playlist=${YT_ID}` +      // required for loop=1 on a single video
  `&controls=0` +
  `&modestbranding=1` +
  `&showinfo=0` +
  `&rel=0` +
  `&iv_load_policy=3` +       // hide video annotations
  `&playsinline=1` +
  `&disablekb=1` +
  `&fs=0`;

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
        <iframe
          data-testid="hero-video-player"
          src={YT_EMBED_URL}
          title="NEX Intro"
          frameBorder="0"
          allow="autoplay; encrypted-media; picture-in-picture"
          allowFullScreen={false}
          loading="eager"
          // Scale to fully cover the container and hide YouTube's edge UI
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[177.77vh] h-[56.25vw] min-w-full min-h-full pointer-events-none"
        />
        {/* Click-catcher overlay so hovering the card never surfaces YouTube's
            branding tooltips — the loop is background-only. */}
        <div className="absolute inset-0 pointer-events-none" />
      </div>

      <div className="metal-divider my-4" />
      <p className="mono-body text-[11px] leading-relaxed text-nex-chrome">
        &gt; <span className="text-nex-gold">Meet the engine</span> · a 30-second look at what NEX deploys for your business.
      </p>
    </div>
  );
};

export default HeroVideoCard;
