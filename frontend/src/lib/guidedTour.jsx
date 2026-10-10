/**
 * GuidedTourProvider — tiny state machine for a step-based narrated
 * tour.  Keeps the mode (idle / auto / manual / paused), current step
 * index, and the browser-speechSynthesis handle that reads the caption
 * aloud.  Replaces trivially with an <audio> element pointed at a
 * pre-rendered MP3 in Phase B — just wire a `url` into each step and
 * swap `playTts(caption)` for `playUrl(step.audio)`.
 */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

const Ctx = createContext(null);

// Rough speech-rate for the browser fallback.  Approximates ElevenLabs
// pacing so the Auto-advance delay feels right once we swap in MP3s.
const WORDS_PER_SECOND = 2.5;
const MIN_STEP_MS = 4000;
const EXTRA_PAD_MS = 1200; // breathing room after audio ends before auto-advance

export function GuidedTourProvider({ script, children }) {
  const [mode, setMode]  = useState("idle"); // idle | auto | manual | paused
  const [step, setStep]  = useState(0);
  const [speaking, setSpeaking] = useState(false);
  const autoTimerRef = useRef(null);
  const utterRef = useRef(null);

  const clearTimer = () => {
    if (autoTimerRef.current) {
      clearTimeout(autoTimerRef.current);
      autoTimerRef.current = null;
    }
  };

  const stopSpeech = useCallback(() => {
    try { window.speechSynthesis?.cancel(); } catch {}
    setSpeaking(false);
    utterRef.current = null;
  }, []);

  const playTts = useCallback((text) => {
    try {
      if (!window.speechSynthesis) return 0;
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 1.0;
      u.pitch = 1.0;
      u.volume = 1.0;
      // Pick an English-US voice when available, else default.
      const voices = window.speechSynthesis.getVoices?.() || [];
      const pick = voices.find((v) => /en[-_]US/i.test(v.lang) && /male|guy|david|rob|mark/i.test(v.name))
                 || voices.find((v) => /en[-_]US/i.test(v.lang))
                 || voices[0];
      if (pick) u.voice = pick;
      u.onend = () => { setSpeaking(false); utterRef.current = null; };
      u.onerror = () => { setSpeaking(false); utterRef.current = null; };
      utterRef.current = u;
      setSpeaking(true);
      window.speechSynthesis.speak(u);
      const words = text.split(/\s+/).filter(Boolean).length;
      return Math.max(MIN_STEP_MS, (words / WORDS_PER_SECOND) * 1000);
    } catch { return 0; }
  }, []);

  const start = useCallback((nextMode) => {
    clearTimer();
    stopSpeech();
    setStep(0);
    setMode(nextMode);
  }, [stopSpeech]);

  const stop = useCallback(() => {
    clearTimer();
    stopSpeech();
    setStep(0);
    setMode("idle");
  }, [stopSpeech]);

  const next = useCallback(() => {
    clearTimer();
    stopSpeech();
    setStep((s) => {
      if (s + 1 >= script.length) {
        setMode("idle");
        return 0;
      }
      return s + 1;
    });
  }, [script.length, stopSpeech]);

  const prev = useCallback(() => {
    clearTimer();
    stopSpeech();
    setStep((s) => Math.max(0, s - 1));
  }, [stopSpeech]);

  const togglePause = useCallback(() => {
    setMode((m) => {
      if (m === "auto") {
        clearTimer();
        stopSpeech();
        return "paused";
      }
      if (m === "paused") return "auto";
      return m;
    });
  }, [stopSpeech]);

  // Whenever the step index or mode changes, speak the current caption
  // and, in auto mode, schedule the next advance.
  useEffect(() => {
    if (mode === "idle" || mode === "paused") return;
    const current = script[step];
    if (!current) return;
    const durationMs = playTts(current.caption);
    if (mode === "auto" && durationMs > 0) {
      clearTimer();
      autoTimerRef.current = setTimeout(() => {
        setStep((s) => {
          if (s + 1 >= script.length) {
            setMode("idle");
            stopSpeech();
            return 0;
          }
          return s + 1;
        });
      }, durationMs + EXTRA_PAD_MS);
    }
    return clearTimer;
  }, [step, mode, script, playTts, stopSpeech]);

  // Cancel any speech synthesis if the component unmounts.
  useEffect(() => () => stopSpeech(), [stopSpeech]);

  // Keyboard shortcuts while a tour is active.
  useEffect(() => {
    if (mode === "idle") return;
    const onKey = (e) => {
      if (e.key === "Escape") stop();
      else if (e.key === "ArrowRight" || e.key === " " || e.key === "Enter") { e.preventDefault(); next(); }
      else if (e.key === "ArrowLeft") prev();
      else if (e.key === "p" || e.key === "P") togglePause();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode, stop, next, prev, togglePause]);

  const value = useMemo(() => ({
    script,
    step,
    mode,
    speaking,
    current: script[step],
    isActive: mode !== "idle",
    isPaused: mode === "paused",
    isAuto: mode === "auto" || mode === "paused",
    start, stop, next, prev, togglePause,
  }), [script, step, mode, speaking, start, stop, next, prev, togglePause]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useGuidedTour = () => {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useGuidedTour must be used inside <GuidedTourProvider>");
  return ctx;
};
