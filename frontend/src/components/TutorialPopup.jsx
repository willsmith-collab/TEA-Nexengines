import React, { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { X, Volume2, VolumeX, Play } from "lucide-react";
import {
  fetchTutorial, isTutorialAvailable, markTutorialSeen,
  optOutAllTutorials, getTitle,
} from "@/lib/tutorials";

/**
 * TutorialWelcomeModal
 * --------------------
 * Big centered welcome modal that opens on first visit to /sandbox.
 * NON-BLOCKING: the prospect can dismiss and start clicking the deck
 * immediately. Backdrop click also dismisses. Only shows if:
 *   - a videoUrl is uploaded for the key
 *   - the user hasn't already seen it
 *   - the user hasn't opted out of tutorials globally
 */
export const TutorialWelcomeModal = ({ tutorialKey = "sandbox.overview", autoOpenDelayMs = 500 }) => {
  const [entry, setEntry] = useState(null);
  const [open, setOpen]   = useState(false);
  const [muted, setMuted] = useState(true);
  const [dontShow, setShow] = useState(false);
  const videoRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!(await isTutorialAvailable(tutorialKey))) return;
      const t = await fetchTutorial(tutorialKey);
      if (cancelled || !t) return;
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
        <>
          {/* Backdrop — click to dismiss (non-blocking behaviour) */}
          <motion.div
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="fixed inset-0 bg-slate-900/70 backdrop-blur-md z-[75]"
            onClick={dismiss}
            data-testid="welcome-backdrop"
          />
          <motion.div
            initial={{ opacity: 0, y: 30, scale: 0.95 }}
            animate={{ opacity: 1, y: 0,  scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.95 }}
            transition={{ type: "spring", damping: 22, stiffness: 240 }}
            className="fixed left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 z-[80] w-full max-w-2xl px-4"
            data-testid="welcome-modal"
          >
            <div className="bg-white rounded-3xl shadow-2xl overflow-hidden">
              <div className="relative bg-slate-900 aspect-video">
                <video
                  ref={videoRef}
                  src={entry.url}
                  autoPlay muted={muted} playsInline
                  className="absolute inset-0 w-full h-full object-cover"
                />
                <button
                  onClick={() => setMuted(m => !m)}
                  data-testid="welcome-mute"
                  className="absolute bottom-3 right-3 flex items-center gap-1.5 px-3 py-2 rounded-lg bg-black/60 hover:bg-black/80 text-white transition-colors"
                  aria-label={muted ? "Unmute" : "Mute"}
                >
                  {muted ? <VolumeX size={14} /> : <Volume2 size={14} />}
                  <span className="text-[10px] uppercase font-bold tracking-widest">
                    {muted ? "Tap for sound" : "Sound on"}
                  </span>
                </button>
                <button
                  onClick={dismiss}
                  data-testid="welcome-close"
                  className="absolute top-3 right-3 w-9 h-9 rounded-full bg-black/60 hover:bg-black/80 text-white flex items-center justify-center"
                  aria-label="Close welcome"
                >
                  <X size={16} />
                </button>
              </div>
              <div className="p-6">
                <div className="text-[10px] uppercase tracking-[0.3em] font-bold text-indigo-700">
                  Welcome to NEX
                </div>
                <h2 className="text-2xl font-bold text-slate-900 mt-1 leading-tight">
                  {entry.title || getTitle(tutorialKey)}
                </h2>
                <p className="text-sm text-slate-600 mt-2 leading-relaxed">
                  Here&apos;s what you&apos;re about to explore. Dismiss anytime to start clicking the deck yourself — every capability has its own short tour inside its side panel.
                </p>
                <div className="flex items-center justify-between mt-5 gap-3 flex-wrap">
                  <label className="flex items-center gap-2 text-[12px] text-slate-500 cursor-pointer select-none">
                    <input type="checkbox" checked={dontShow} onChange={e => setShow(e.target.checked)}
                           data-testid="welcome-optout" className="accent-indigo-600" />
                    Don&apos;t show tutorials again
                  </label>
                  <button
                    onClick={dismiss}
                    data-testid="welcome-start"
                    className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-cyan-500 text-white text-[12px] font-bold uppercase tracking-widest hover:shadow-lg transition-all flex items-center gap-2"
                  >
                    <Play size={13} /> Start the demo
                  </button>
                </div>
              </div>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
};

/**
 * TutorialInline
 * --------------
 * Compact video block rendered INSIDE the drawer, above the Score 10 card.
 * Auto-plays muted the moment the drawer opens. Users can unmute or fully
 * collapse it. Silent no-op if no clip is uploaded for the key.
 */
export const TutorialInline = ({ tutorialKey }) => {
  const [entry, setEntry] = useState(null);
  const [muted, setMuted] = useState(true);
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!(await isTutorialAvailable(tutorialKey))) return;
      const t = await fetchTutorial(tutorialKey);
      if (!cancelled && t) setEntry(t);
    })();
    return () => { cancelled = true; };
  }, [tutorialKey]);

  if (!entry) return null;
  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        data-testid="inline-expand"
        className="w-full mb-4 flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-[11px] font-bold uppercase tracking-widest transition-colors"
      >
        <Play size={12} /> Replay tour
      </button>
    );
  }

  const onDismiss = () => {
    markTutorialSeen(tutorialKey);
    setCollapsed(true);
  };

  return (
    <div className="mb-4 rounded-xl overflow-hidden border border-slate-200 shadow-sm" data-testid="inline-tutorial">
      <div className="relative bg-slate-900 aspect-video">
        <video
          src={entry.url}
          autoPlay muted={muted} playsInline loop
          className="absolute inset-0 w-full h-full object-cover"
        />
        <button
          onClick={() => setMuted(m => !m)}
          data-testid="inline-mute"
          className="absolute bottom-2 right-2 w-8 h-8 rounded-full bg-black/60 hover:bg-black/80 text-white flex items-center justify-center transition-colors"
          aria-label={muted ? "Unmute" : "Mute"}
        >
          {muted ? <VolumeX size={12} /> : <Volume2 size={12} />}
        </button>
        <button
          onClick={onDismiss}
          data-testid="inline-close"
          className="absolute top-2 right-2 w-8 h-8 rounded-full bg-black/60 hover:bg-black/80 text-white flex items-center justify-center transition-colors"
          aria-label="Collapse tour"
        >
          <X size={12} />
        </button>
        <div className="absolute bottom-2 left-2 text-[9px] font-bold uppercase tracking-widest text-white/90 bg-indigo-600 px-2 py-1 rounded">
          15-sec tour
        </div>
      </div>
    </div>
  );
};

export default TutorialInline;
