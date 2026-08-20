import React, { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { X, Play, Volume2, VolumeX } from "lucide-react";
import {
  fetchTutorial, isTutorialAvailable, markTutorialSeen,
  optOutAllTutorials, getTitle,
} from "@/lib/tutorials";

/**
 * TutorialPopup
 * -------------
 * Slides in from the bottom-right whenever a tutorial video is available
 * for the given key. Manifest is loaded async from /api/tutorials so a
 * clip uploaded via /admin/tutorials becomes live instantly.
 */
const TutorialPopup = ({ tutorialKey, autoOpenDelayMs = 800 }) => {
  const [entry, setEntry] = useState(null);
  const [open, setOpen]   = useState(false);
  const [muted, setMuted] = useState(true);
  const [dontShow, setShow] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const available = await isTutorialAvailable(tutorialKey);
      if (!available || cancelled) return;
      const t = await fetchTutorial(tutorialKey);
      if (cancelled) return;
      setEntry(t);
      setTimeout(() => { if (!cancelled) setOpen(true); }, autoOpenDelayMs);
    })();
    return () => { cancelled = true; };
  }, [tutorialKey, autoOpenDelayMs]);

  const dismiss = () => {
    markTutorialSeen(tutorialKey);
    if (dontShow) optOutAllTutorials();
    setOpen(false);
  };

  if (!entry) return null;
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
          <div className="relative bg-slate-900 aspect-video">
            <video src={entry.url} autoPlay muted={muted} playsInline loop
                   className="absolute inset-0 w-full h-full object-cover" />
            <button
              onClick={() => setMuted(m => !m)}
              data-testid="tutorial-mute"
              className="absolute bottom-2 right-2 w-8 h-8 rounded-full bg-black/60 hover:bg-black/80 text-white flex items-center justify-center transition-colors"
              aria-label={muted ? "Unmute tutorial" : "Mute tutorial"}
            >
              {muted ? <VolumeX size={13} /> : <Volume2 size={13} />}
            </button>
            <button
              onClick={dismiss}
              data-testid="tutorial-close"
              className="absolute top-2 right-2 w-8 h-8 rounded-full bg-black/60 hover:bg-black/80 text-white flex items-center justify-center transition-colors"
              aria-label="Close tutorial"
            >
              <X size={14} />
            </button>
          </div>
          <div className="p-4">
            <div className="text-[10px] uppercase tracking-[0.25em] font-bold text-indigo-700">15-sec Tour</div>
            <div className="text-sm font-bold text-slate-900 mt-1 leading-snug">{entry.title || getTitle(tutorialKey)}</div>
            <label className="flex items-center gap-2 text-[11px] text-slate-500 mt-3 cursor-pointer select-none">
              <input type="checkbox" checked={dontShow} onChange={e => setShow(e.target.checked)}
                     data-testid="tutorial-optout" className="accent-indigo-600" />
              Don&apos;t show tutorials again
            </label>
            <button onClick={dismiss} data-testid="tutorial-gotit"
                    className="w-full mt-3 py-2 rounded-lg bg-slate-900 text-white text-[11px] font-bold uppercase tracking-widest hover:bg-slate-800 transition-colors">
              Got it
            </button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};

export default TutorialPopup;
