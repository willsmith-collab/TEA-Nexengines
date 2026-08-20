import React, { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { X, Play, Volume2, VolumeX } from "lucide-react";
import {
  getTutorial,
  isTutorialAvailable,
  markTutorialSeen,
  optOutAllTutorials,
} from "@/lib/tutorials";

/**
 * TutorialPopup
 * -------------
 * Slides in from the bottom-right on any page where a tutorial is registered.
 * Renders nothing if the tutorial key is missing, has no video URL, the user
 * has opted out globally, or has already seen this clip (localStorage-scoped).
 */
const TutorialPopup = ({ tutorialKey, autoOpenDelayMs = 800 }) => {
  const [open, setOpen]     = useState(false);
  const [muted, setMuted]   = useState(true);
  const [dontShow, setShow] = useState(false);
  const t = getTutorial(tutorialKey);

  useEffect(() => {
    if (!isTutorialAvailable(tutorialKey)) return;
    const timer = setTimeout(() => setOpen(true), autoOpenDelayMs);
    return () => clearTimeout(timer);
  }, [tutorialKey, autoOpenDelayMs]);

  const dismiss = () => {
    markTutorialSeen(tutorialKey);
    if (dontShow) optOutAllTutorials();
    setOpen(false);
  };

  if (!t) return null;
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="tutorial"
          initial={{ opacity: 0, y: 40, scale: 0.96 }}
          animate={{ opacity: 1, y: 0,  scale: 1 }}
          exit={{ opacity: 0, y: 40, scale: 0.96 }}
          transition={{ type: "spring", damping: 22, stiffness: 250 }}
          className="fixed bottom-5 right-5 z-[80] w-[380px] max-w-[92vw] bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden"
          data-testid="tutorial-popup"
        >
          <div className="relative bg-gradient-to-br from-indigo-600 to-cyan-500 aspect-video">
            {t.videoUrl ? (
              <video src={t.videoUrl} autoPlay muted={muted} playsInline loop
                     className="absolute inset-0 w-full h-full object-cover" />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center text-white">
                <Play size={40} strokeWidth={1.5} className="opacity-80" />
              </div>
            )}
            <button
              onClick={() => setMuted(m => !m)}
              data-testid="tutorial-mute"
              className="absolute bottom-2 right-2 w-8 h-8 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition-colors"
              aria-label={muted ? "Unmute tutorial" : "Mute tutorial"}
            >
              {muted ? <VolumeX size={13} /> : <Volume2 size={13} />}
            </button>
            <button
              onClick={dismiss}
              data-testid="tutorial-close"
              className="absolute top-2 right-2 w-8 h-8 rounded-full bg-black/50 hover:bg-black/70 text-white flex items-center justify-center transition-colors"
              aria-label="Close tutorial"
            >
              <X size={14} />
            </button>
          </div>
          <div className="p-4">
            <div className="text-[10px] uppercase tracking-[0.25em] font-bold text-indigo-700">
              15-sec Tour
            </div>
            <div className="text-sm font-bold text-slate-900 mt-1 leading-snug">{t.title}</div>
            <label className="flex items-center gap-2 text-[11px] text-slate-500 mt-3 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={dontShow}
                onChange={e => setShow(e.target.checked)}
                data-testid="tutorial-optout"
                className="accent-indigo-600"
              />
              Don&apos;t show tutorials again
            </label>
            <button
              onClick={dismiss}
              data-testid="tutorial-gotit"
              className="w-full mt-3 py-2 rounded-lg bg-slate-900 text-white text-[11px] font-bold uppercase tracking-widest hover:bg-slate-800 transition-colors"
            >
              Got it
            </button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};

export default TutorialPopup;
