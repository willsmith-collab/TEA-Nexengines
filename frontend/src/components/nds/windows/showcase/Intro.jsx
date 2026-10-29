import React from "react";
import { motion } from "framer-motion";

/** Soft warm pad made in the browser (no file): slow fade in, fadeOut(sec) ramps to silence and stops. */
export function startPad() {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return { fadeOut: () => {} };
  const ctx = new Ctx();
  ctx.resume().catch(() => {});
  const out = ctx.createGain();
  out.gain.setValueAtTime(0, ctx.currentTime);
  out.gain.linearRampToValueAtTime(0.16, ctx.currentTime + 3.4);
  const lp = ctx.createBiquadFilter();
  lp.type = "lowpass"; lp.frequency.value = 900; lp.Q.value = 0.3;
  lp.connect(out); out.connect(ctx.destination);
  const lfo = ctx.createOscillator(); const lfoGain = ctx.createGain();
  lfo.frequency.value = 0.12; lfoGain.gain.value = 260; lfo.connect(lfoGain); lfoGain.connect(lp.frequency); lfo.start();
  const oscs = [[110, "sine", 0.5], [164.81, "sine", 0.32], [220, "triangle", 0.18], [277.18, "sine", 0.16], [329.63, "sine", 0.1]].flatMap(([f, type, g]) => [-4, 4].map((cents) => {
    const o = ctx.createOscillator(); const og = ctx.createGain();
    o.type = type; o.frequency.value = f; o.detune.value = cents; og.gain.value = g / 2;
    o.connect(og); og.connect(lp); o.start();
    return o;
  }));
  let done = false;
  return {
    fadeOut(sec = 1.8) {
      if (done) return; done = true;
      const t = ctx.currentTime;
      out.gain.cancelScheduledValues(t); out.gain.setValueAtTime(out.gain.value, t); out.gain.linearRampToValueAtTime(0, t + sec);
      setTimeout(() => { [...oscs, lfo].forEach((o) => { try { o.stop(); } catch { /* already stopped */ } }); ctx.close().catch(() => {}); }, sec * 1000 + 200);
    },
  };
}

export function IntroCard() {
  return (
    <div data-testid="show-intro" className="absolute inset-0 bg-[#030408] flex items-center justify-center">
      <motion.div className="absolute w-[60vmin] h-[60vmin] rounded-full" style={{ background: "radial-gradient(circle, rgba(212,160,23,0.16), transparent 65%)", filter: "blur(40px)" }}
        initial={{ opacity: 0, scale: 0.3 }} animate={{ opacity: 1, scale: 1.1 }} exit={{ opacity: 0, scale: 0.3 }} transition={{ duration: 3.4, ease: "easeInOut" }} />
      <motion.img src="/tea-medallion.png" alt="The Exchange Alliance" data-testid="show-intro-logo" className="relative w-[34vmin] h-[34vmin] object-contain drop-shadow-[0_0_40px_rgba(212,160,23,0.25)]"
        initial={{ opacity: 0, scale: 0.35 }} animate={{ opacity: 1, scale: 1, transition: { scale: { duration: 3.4, ease: [0.45, 0, 0.25, 1] }, opacity: { duration: 1.2 } } }}
        exit={{ opacity: 0, scale: 0.35, transition: { duration: 1.6, ease: [0.55, 0, 0.75, 0.4] } }} />
    </div>
  );
}
