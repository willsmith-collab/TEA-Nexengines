import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { SkipForward } from "lucide-react";
import { IntroParticles } from "@/components/clientDemo/intro/IntroFx";

const GOLD = ["#F4D88A", "#D4AF37", "#C9A227", "#FFF4CC"];
const TITLE = "THE EXCHANGE ALLIANCE";
const BEATS = { medallion: 500, sweep: 1700, title: 2800, subtitle: 4300, tagline: 5600, mandate: 6900 };
const MIN_MS = 9800;
const MAX_MS = 17000;

function useBeat() {
  const [t, setT] = useState(0);
  useEffect(() => {
    const ids = Object.values(BEATS).map((ms) => setTimeout(() => setT(ms), ms));
    return () => ids.forEach(clearTimeout);
  }, []);
  return (key) => t >= BEATS[key];
}

function TypedTitle() {
  const [n, setN] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setN((x) => (x >= TITLE.length ? x : x + 1)), 48);
    return () => clearInterval(id);
  }, []);
  return (
    <h1 data-testid="exchange-intro-title" className="font-extrabold tracking-[0.08em] text-3xl sm:text-5xl lg:text-6xl bg-gradient-to-b from-[#FFF4CC] via-[#F4D88A] to-[#C9A227] bg-clip-text text-transparent">
      {TITLE.slice(0, n)}
      <span className="inline-block w-[3px] h-[0.9em] align-[-0.1em] ml-1 bg-[#F4D88A] animate-pulse" style={{ opacity: n >= TITLE.length ? 0 : 1 }} />
    </h1>
  );
}

function Medallion({ logoUrl, sweep }) {
  return (
    <div className="relative w-44 h-44 sm:w-56 sm:h-56">
      <svg className="absolute -inset-4 w-[calc(100%+2rem)] h-[calc(100%+2rem)] -rotate-90" viewBox="0 0 100 100" aria-hidden>
        <motion.circle cx="50" cy="50" r="47" fill="none" stroke="#D4AF37" strokeWidth="1.2" strokeLinecap="round"
          style={{ filter: "drop-shadow(0 0 4px #F4D88A)" }}
          initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.3, ease: "easeInOut" }} />
      </svg>
      <motion.div aria-hidden className="absolute -inset-10 rounded-full blur-3xl"
        style={{ background: "radial-gradient(circle, rgba(212,175,55,0.45), transparent 65%)" }}
        initial={{ opacity: 0 }} animate={{ opacity: [0, 1, 0.7] }} transition={{ duration: 2.2 }} />
      <motion.div className="relative w-full h-full rounded-full overflow-hidden"
        initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}
        transition={{ delay: BEATS.medallion / 1000, duration: 1, ease: [0.2, 0.8, 0.2, 1] }}>
        {logoUrl && <img src={logoUrl} alt="The Exchange Alliance" data-testid="exchange-intro-medallion" className="w-full h-full object-contain" />}
        {sweep && (
          <motion.div aria-hidden data-testid="exchange-intro-sweep" className="absolute inset-y-0 w-1/3 -skew-x-12"
            style={{ background: "linear-gradient(90deg, transparent, rgba(224,255,252,0.85), transparent)", mixBlendMode: "screen" }}
            initial={{ x: "-120%" }} animate={{ x: "320%" }} transition={{ duration: 1.1, ease: "easeInOut" }} />
        )}
      </motion.div>
    </div>
  );
}

export default function ExchangeIntro({ logoUrl, musicUrl, narrationUrl, onClose }) {
  const at = useBeat();
  const [leaving, setLeaving] = useState(false);
  const media = useRef([]);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const started = Date.now();
    let narrationDone = !narrationUrl;
    const leave = () => { setLeaving(true); setTimeout(() => closeRef.current(), 700); };
    const tryLeave = () => { if (narrationDone) setTimeout(leave, Math.max(0, MIN_MS - (Date.now() - started))); };
    const m = musicUrl ? new Audio(musicUrl) : null;
    const n = narrationUrl ? new Audio(narrationUrl) : null;
    media.current = [m, n];
    if (m) { m.volume = 0.55; m.play().catch(() => {}); }
    let nt;
    if (n) {
      n.onended = () => { narrationDone = true; setTimeout(tryLeave, 900); };
      n.onerror = () => { narrationDone = true; tryLeave(); };
      nt = setTimeout(() => n.play().catch(() => { narrationDone = true; tryLeave(); }), 700);
    } else tryLeave();
    const cap = setTimeout(leave, MAX_MS);
    return () => {
      clearTimeout(nt); clearTimeout(cap);
      [m, n].forEach((el) => { if (el) { el.onended = null; el.onerror = null; el.pause(); el.src = ""; } });
    };
  }, [musicUrl, narrationUrl]);

  const skip = () => { media.current.forEach((el) => { try { el?.pause(); } catch {} }); onClose(); };

  return (
    <motion.div data-testid="exchange-intro" className="fixed inset-0 z-[130] bg-[#0A0612] text-white overflow-hidden flex items-center justify-center"
      initial={{ opacity: 0 }} animate={{ opacity: leaving ? 0 : 1 }} transition={{ duration: 0.7 }}>
      <div aria-hidden className="absolute inset-0 opacity-60" style={{ background: "radial-gradient(ellipse at 50% 40%, rgba(27,67,50,0.55), transparent 60%), radial-gradient(ellipse at 50% 110%, rgba(15,118,110,0.35), transparent 55%)" }} />
      {at("tagline") && <IntroParticles count={54} colors={GOLD} />}

      <div className="relative z-10 flex flex-col items-center text-center px-6">
        <Medallion logoUrl={logoUrl} sweep={at("sweep")} />
        <div className="mt-10 min-h-[1.2em]">{at("title") && <TypedTitle />}</div>
        <AnimatePresence>
          {at("subtitle") && (
            <motion.p key="sub" data-testid="exchange-intro-subtitle" className="mt-4 font-mono text-xs sm:text-sm uppercase text-[#F4D88A]/90"
              initial={{ opacity: 0, letterSpacing: "0.7em" }} animate={{ opacity: 1, letterSpacing: "0.34em" }} transition={{ duration: 0.9 }}>
              UCMS Life Pass Platform
            </motion.p>
          )}
        </AnimatePresence>
        <div className="mt-10 h-px w-40 bg-gradient-to-r from-transparent via-[#D4AF37] to-transparent" style={{ opacity: at("tagline") ? 1 : 0, transition: "opacity .6s" }} />
        {at("tagline") && (
          <motion.p data-testid="exchange-intro-tagline" className="mt-6 text-lg sm:text-2xl lg:text-3xl font-light italic text-[#FAFAF7]"
            initial={{ opacity: 0, y: 14, filter: "blur(6px)" }} animate={{ opacity: 1, y: 0, filter: "blur(0px)" }} transition={{ duration: 0.8 }}>
            Serving the Last, the Least and the Lost
          </motion.p>
        )}
        {at("mandate") && (
          <motion.p data-testid="exchange-intro-mandate" className="mt-3 font-mono text-[11px] sm:text-xs tracking-[0.4em] uppercase text-[#D4AF37]"
            initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.7 }}>
            His Mission · His Mandate
          </motion.p>
        )}
      </div>

      <button type="button" onClick={skip} data-testid="exchange-intro-skip"
        className="absolute top-5 right-5 z-20 inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/5 border border-[#D4AF37]/30 text-[#F4D88A] hover:bg-[#D4AF37]/15 font-mono text-[10px] tracking-[0.16em] uppercase transition-colors">
        Skip <SkipForward className="w-3.5 h-3.5" />
      </button>
    </motion.div>
  );
}
