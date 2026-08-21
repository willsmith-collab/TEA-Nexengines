import React from "react";

/**
 * DemoYouTubeHero
 * ---------------
 * Background-style YouTube embed for the /demo page. Auto-plays, muted,
 * loops forever, no controls, no branding — pure ambient video that
 * introduces the three engines before the interactive tabs kick in.
 *
 * Delivery goes through YouTube's global CDN via the privacy-enhanced
 * `youtube-nocookie.com` domain (which also has the widest embed
 * compatibility across content-restricted videos).
 */
const YT_ID = "ZteeLN_ddpl";
const YT_EMBED_URL =
  `https://www.youtube-nocookie.com/embed/${YT_ID}` +
  `?autoplay=1` +
  `&mute=1` +
  `&loop=1` +
  `&playlist=${YT_ID}` +      // required for loop=1 on a single video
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
        <span className="mono-label">// NEX_LIVE_TOUR</span>
        <span className="flex items-center gap-2 mono-body text-[11px]">
          <span className="w-1.5 h-1.5 rounded-full bg-nex-gold animate-pulse-gold" />
          LIVE LOOP
        </span>
      </div>

      <div className="relative aspect-video w-full overflow-hidden bg-black">
        <iframe
          data-testid="demo-youtube-player"
          src={YT_EMBED_URL}
          title="NEX Live Tour"
          frameBorder="0"
          allow="autoplay; encrypted-media; picture-in-picture"
          allowFullScreen={false}
          loading="eager"
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[177.77vh] h-[56.25vw] min-w-full min-h-full pointer-events-none"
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
