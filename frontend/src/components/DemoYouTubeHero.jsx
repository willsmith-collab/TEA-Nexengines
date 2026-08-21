import React from "react";

/**
 * DemoYouTubeHero
 * ---------------
 * Background-style YouTube embed for the /demo (Client Demo) section.
 * Auto-plays, muted, loops forever, no controls — pure ambient video
 * that introduces the three engines above the interactive tabs.
 *
 * Uses the exact embed URL specified by the client:
 *   https://www.youtube.com/embed/ZteeLN_ddpI?playlist=ZteeLN_ddpI&autoplay=1&mute=1&loop=1
 */
const YT_ID = "ZteeLN_ddpl";
const YT_EMBED_URL =
  `https://www.youtube.com/embed/${YT_ID}` +
  `?playlist=${YT_ID}` +      // required for loop=1 on a single video
  `&autoplay=1` +
  `&mute=1` +
  `&loop=1` +
  `&controls=0` +
  `&modestbranding=1` +
  `&showinfo=0` +
  `&rel=0` +
  `&iv_load_policy=3` +
  `&playsinline=1` +
  `&disablekb=1` +
  `&fs=0`;

const DemoYouTubeHero = () => {
  return (
    <div
      data-testid="demo-youtube-hero"
      className="card-industrial corner-tick p-4 relative overflow-hidden scanline mb-10"
    >
      <div className="flex items-center justify-between mb-4">
        <span className="mono-label">// NEX_CLIENT_DEMO</span>
        <span className="flex items-center gap-2 mono-body text-[11px]">
          <span className="w-1.5 h-1.5 rounded-full bg-nex-gold animate-pulse-gold" />
          LIVE LOOP
        </span>
      </div>

      <div className="relative aspect-video w-full overflow-hidden bg-black">
        <iframe
          data-testid="demo-youtube-player"
          src={YT_EMBED_URL}
          title="NEX Client Demo"
          frameBorder="0"
          allow="autoplay; encrypted-media; picture-in-picture"
          allowFullScreen={false}
          loading="eager"
          className="absolute inset-0 w-full h-full pointer-events-none"
        />
      </div>

      <div className="metal-divider my-4" />
      <p className="mono-body text-[11px] leading-relaxed text-nex-chrome">
        &gt; <span className="text-nex-gold">Watch the platform live</span> · then touch every engine yourself below.
      </p>
    </div>
  );
};

export default DemoYouTubeHero;
