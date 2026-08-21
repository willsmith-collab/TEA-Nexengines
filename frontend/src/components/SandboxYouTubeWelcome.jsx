import React, { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { X, Play, Maximize2 } from "lucide-react";

/**
 * SandboxYouTubeWelcome
 * ---------------------
 * Corner-anchored welcome popup that auto-plays the NEX platform-tour
 * YouTube video on first visit to /sandbox and /admin/sandbox. Follows
 * the same UX pattern as TutorialWelcomeModal:
 *
 *   1. Full-size modal opens in the bottom-right corner (no backdrop,
 *      no blur, deck cards behind it stay 100% clickable).
 *   2. "Start The Demo" collapses the video into a floating picture-
 *      in-picture window that keeps playing while the prospect explores
 *      the deck.
 *   3. X button fully dismisses. Modal is remembered as "seen" via
 *      localStorage so it never re-opens for the same visitor.
 *
 * Uses YouTube's privacy-enhanced `youtube-nocookie.com` embed for
 * background-style playback (autoplay, muted, looped, no controls, no
 * branding). YouTube's global CDN handles delivery so the first frame
 * is near-instant from anywhere in the world.
 */
const YT_ID = "ZteeLN_ddpl";
const SEEN_KEY = "nex_sandbox_yt_welcome_seen";

const buildEmbedUrl = (mute) =>
  `https://www.youtube-nocookie.com/embed/${YT_ID}` +
  `?autoplay=1` +
  `&mute=${mute ? 1 : 0}` +
  `&loop=1` +
  `&playlist=${YT_ID}` +
  `&controls=0` +
  `&modestbranding=1` +
  `&showinfo=0` +
  `&rel=0` +
  `&iv_load_policy=3` +
  `&playsinline=1` +
  `&disablekb=1` +
  `&fs=0`;

const SandboxYouTubeWelcome = ({ autoOpenDelayMs = 500 }) => {
  const [open, setOpen] = useState(false);
  const [pip,  setPip]  = useState(false);

  useEffect(() => {
    if (localStorage.getItem(SEEN_KEY) === "1") return;
    const t = setTimeout(() => setOpen(true), autoOpenDelayMs);
    return () => clearTimeout(t);
  }, [autoOpenDelayMs]);

  const startDemo = () => {
    localStorage.setItem(SEEN_KEY, "1");
    setOpen(false);
    setPip(true);
  };

  const dismissFully = () => {
    localStorage.setItem(SEEN_KEY, "1");
    setOpen(false);
    setPip(false);
  };

  return (
    <>
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, x: 40, scale: 0.96 }}
            animate={{ opacity: 1, x: 0,  scale: 1 }}
            exit={{ opacity: 0, x: 40, scale: 0.96 }}
            transition={{ type: "spring", damping: 24, stiffness: 260 }}
            className="fixed bottom-6 right-6 z-[80] w-full max-w-3xl md:max-w-4xl"
            data-testid="sandbox-yt-welcome"
          >
            <div className="bg-white rounded-2xl shadow-2xl ring-1 ring-slate-900/10 overflow-hidden">
              <div className="relative bg-slate-900 aspect-video">
                <iframe
                  src={buildEmbedUrl(true)}
                  title="NEX Platform Tour"
                  frameBorder="0"
                  allow="autoplay; encrypted-media; picture-in-picture"
                  allowFullScreen={false}
                  loading="eager"
                  className="absolute inset-0 w-full h-full"
                />
                <button
                  onClick={dismissFully}
                  data-testid="sandbox-yt-close"
                  className="absolute top-3 right-3 w-9 h-9 rounded-full bg-black/70 hover:bg-black/90 text-white flex items-center justify-center z-10"
                  aria-label="Close welcome"
                >
                  <X size={16} />
                </button>
              </div>
              <div className="p-5">
                <div className="text-[10px] uppercase tracking-[0.3em] font-bold text-indigo-700">
                  Welcome to NEX
                </div>
                <h2 className="text-xl font-bold text-slate-900 mt-1 leading-tight">
                  A Live Look at Your Custom Business Engine
                </h2>
                <p className="text-sm text-slate-600 mt-2 leading-relaxed">
                  Click any card on the deck to see it in action — the presenter keeps talking in the corner.
                </p>
                <div className="flex items-center justify-end mt-4 gap-3 flex-wrap">
                  <button
                    onClick={startDemo}
                    data-testid="sandbox-yt-start"
                    className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-cyan-500 text-white text-[12px] font-bold uppercase tracking-widest hover:shadow-lg transition-all flex items-center gap-2"
                  >
                    <Play size={13} /> Start the demo
                  </button>
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Floating picture-in-picture — video keeps playing in a corner
          while the prospect explores the deck. */}
      <AnimatePresence>
        {pip && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.9 }}
            animate={{ opacity: 1, y: 0,  scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.9 }}
            transition={{ type: "spring", damping: 22, stiffness: 260 }}
            className="fixed bottom-4 right-4 z-[70] w-96 rounded-xl overflow-hidden shadow-2xl ring-1 ring-slate-900/20 bg-slate-900"
            data-testid="sandbox-yt-pip"
          >
            <div className="relative aspect-video">
              <iframe
                src={buildEmbedUrl(true)}
                title="NEX Platform Tour"
                frameBorder="0"
                allow="autoplay; encrypted-media; picture-in-picture"
                allowFullScreen={false}
                loading="eager"
                className="absolute inset-0 w-full h-full pointer-events-none"
              />
              <button
                onClick={() => { setPip(false); setOpen(true); }}
                data-testid="sandbox-yt-pip-expand"
                className="absolute bottom-1.5 left-1.5 w-7 h-7 rounded-full bg-black/70 hover:bg-black/90 text-white flex items-center justify-center z-10"
                aria-label="Expand"
              >
                <Maximize2 size={11} />
              </button>
              <button
                onClick={dismissFully}
                data-testid="sandbox-yt-pip-close"
                className="absolute top-1.5 right-1.5 w-7 h-7 rounded-full bg-black/70 hover:bg-black/90 text-white flex items-center justify-center z-10"
                aria-label="Close"
              >
                <X size={11} />
              </button>
              <div className="absolute top-1.5 left-1.5 text-[8px] font-bold uppercase tracking-widest text-white/95 bg-indigo-600 px-1.5 py-0.5 rounded z-10">
                Live tour
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
};

export default SandboxYouTubeWelcome;
