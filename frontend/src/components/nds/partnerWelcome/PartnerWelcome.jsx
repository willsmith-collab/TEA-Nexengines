import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowLeft, ArrowRight, Loader2, Pause, Play, Sparkles, Volume2, X } from "lucide-react";
import { apiClient } from "@/lib/auth";
import { PartnerScene } from "@/components/nds/partnerWelcome/PartnerScenes";

const gold = "bg-gradient-to-r from-[#f0d27a] via-[#d4a017] to-[#b8860b] text-black shadow-[0_0_30px_rgba(212,160,23,0.4)]";
const ghost = "inline-flex items-center gap-1 rounded-full border border-white/15 px-4 py-2.5 text-sm hover:border-[#d4a017]/60 transition-colors";

function useNarration(steps, audioPath) {
  const urls = useRef({});
  const get = (n) => {
    if (!urls.current[n]) urls.current[n] = apiClient.get(audioPath(n), { responseType: "blob" }).then((r) => URL.createObjectURL(r.data));
    return urls.current[n];
  };
  useEffect(() => () => Object.values(urls.current).forEach((p) => p.then(URL.revokeObjectURL, () => {})), []);
  return (n) => (steps && n < steps.length ? get(n) : Promise.reject());
}

const PARTNER_COPY = {
  kicker: "Partner welcome", title: (d) => <>Welcome to the Alliance, <span className="bg-gradient-to-r from-[#f0d27a] to-[#d4a017] bg-clip-text text-transparent">{d.first_name}</span>.</>,
  replayTitle: "Your partner welcome", text: "Before you dive in, take three minutes to see who we are, what we're building together, and everything this platform puts at your fingertips.",
  finish: "Enter the platform",
};

function Start({ d, replay, closable, onStart, onClose, copy }) {
  const mins = Math.max(1, Math.round(d.steps.reduce((n, s) => n + s.text.split(" ").length, 0) / 160));
  return (
    <motion.div initial={{ opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }} className="max-w-2xl mx-auto space-y-6 pt-16 sm:pt-28 px-5" data-testid="pw-start">
      <div className="inline-flex items-center gap-2 rounded-full border border-[#d4a017]/40 bg-[#d4a017]/10 px-3 py-1 text-[11px] uppercase tracking-[0.3em] text-[#f0d27a]"><Sparkles className="h-3.5 w-3.5" /> {copy.kicker}</div>
      <h1 className="text-4xl sm:text-5xl lg:text-6xl font-semibold leading-[1.05]">{replay ? copy.replayTitle : copy.title(d)}</h1>
      <p className="text-base text-white/70 max-w-xl">{replay ? "Watch it again any time." : copy.text}</p>
      <p className="text-xs text-white/45">About {mins} minutes · turn your sound on</p>
      <div className="flex flex-wrap gap-3">
        <button type="button" onClick={onStart} data-testid="pw-play" className={`inline-flex items-center gap-2 rounded-full px-7 py-3.5 font-semibold transition-transform hover:scale-[1.03] ${gold}`}><Play className="h-4 w-4" /> Play the welcome</button>
        {(replay || closable) && <button type="button" onClick={onClose} data-testid="pw-close-start" className={ghost}>Close</button>}
      </div>
    </motion.div>
  );
}

/** Narrated, animated tour. First time: each step must be heard before moving on. Replay: free to skip and close. */
export function NarratedTour({ load = () => apiClient.get("/partner-welcome"), audioPath = (n) => `/partner-welcome/audio/${n}`, Scene = PartnerScene, copy = PARTNER_COPY, testid = "partner-welcome", replay = false, closable = false, onDone, onClose }) {
  const [d, setD] = useState(null);
  const [i, setI] = useState(-1);
  const [paused, setPaused] = useState(false);
  const [heard, setHeard] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const audio = useRef(null);
  const fallback = useRef();
  const narration = useNarration(d?.steps, audioPath);
  useEffect(() => { load().then((r) => setD(r.data)).catch((e) => setError(e?.response?.status === 404 && typeof e.response.data?.detail === "string" ? e.response.data.detail : "Couldn't load your welcome. Refresh to try again.")); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const last = d ? d.steps.length - 1 : 0;
  const markHeard = (n) => setHeard((h) => ({ ...h, [n]: true }));
  const failed = () => { setLoading(false); clearTimeout(fallback.current); fallback.current = setTimeout(() => markHeard(i), Math.max(6000, d.steps[i].text.length * 55)); };
  useEffect(() => {
    const a = audio.current;
    if (i < 0 || !a) return undefined;
    clearTimeout(fallback.current); setLoading(true); setPaused(false); a.pause();
    let live = true;
    narration(i).then((u) => { if (!live) return; a.src = u; a.play().catch(() => setPaused(true)); }, () => live && failed());
    narration(i + 1).catch(() => {});
    return () => { live = false; clearTimeout(fallback.current); };
  }, [i]); // eslint-disable-line react-hooks/exhaustive-deps
  const ended = () => { markHeard(i); if (i < last) setTimeout(() => setI((n) => (n === i ? n + 1 : n)), 900); };
  const toggle = () => { const a = audio.current; if (a.paused) { a.play(); setPaused(false); } else { a.pause(); setPaused(true); } };
  const finish = () => { audio.current?.pause(); onDone(); };
  const close = () => { audio.current?.pause(); onClose(); };
  const step = d?.steps[i];
  const canNext = replay || heard[i];
  return (
    <div data-testid={testid} className="fixed inset-0 z-[200] bg-[#05040a] text-white overflow-y-auto overflow-x-hidden">
      <div aria-hidden className="pointer-events-none fixed inset-0"><span className="tea-aurora absolute -top-40 -left-32 h-[520px] w-[520px] rounded-full bg-[#d4a017]/25 blur-[120px]" /><span className="tea-aurora tea-aurora-b absolute -bottom-40 right-[-120px] h-[560px] w-[560px] rounded-full bg-teal-400/15 blur-[130px]" /></div>
      <audio ref={audio} onPlaying={() => setLoading(false)} onEnded={ended} onError={() => i >= 0 && failed()} data-testid="pw-audio" />
      {error ? <p className="relative p-8 text-red-300" data-testid="pw-error">{error}</p> : !d ? <div className="relative p-8 flex items-center gap-2 text-white/60"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>
        : i < 0 ? <div className="relative"><Start d={d} replay={replay} closable={closable} onStart={() => setI(0)} onClose={close} copy={copy} /></div> : (
          <div className="relative min-h-full max-w-6xl mx-auto px-4 py-5 sm:py-10 grid gap-5 sm:gap-10 md:grid-cols-[minmax(0,460px)_1fr] md:items-center">
            <div className="h-[48vh] min-h-[340px] md:h-[600px] w-full max-w-[460px] mx-auto">
              <AnimatePresence mode="wait"><motion.div key={i} className="h-full" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 1.03 }} transition={{ duration: 0.35 }}><Scene step={step} name={d.first_name} /></motion.div></AnimatePresence>
            </div>
            <section data-testid="pw-caption" className="space-y-5 pb-8">
              <div className="flex gap-1" data-testid="pw-progress">{d.steps.map((_, n) => <span key={n} className={`h-1 flex-1 rounded-full transition-colors duration-500 ${n < i || heard[n] ? "bg-[#d4a017]" : n === i ? "bg-[#d4a017]/60 animate-pulse" : "bg-white/15"}`} />)}</div>
              <AnimatePresence mode="wait"><motion.div key={i} initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -20 }} transition={{ duration: 0.35 }} className="space-y-3">
                <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.3em] text-[#f0d27a]"><Volume2 className="h-3.5 w-3.5" /> {step.kicker}{loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}</div>
                <h2 className="text-3xl sm:text-4xl font-semibold leading-tight" data-testid="pw-step-title">{step.title}</h2>
                <p className="text-sm sm:text-base leading-relaxed text-white/70" data-testid="pw-step-text">{step.text}</p>
              </motion.div></AnimatePresence>
              <div className="text-xs text-white/45" data-testid="pw-step-count">Step {i + 1} of {d.steps.length}{!canNext && " · listen to continue"}</div>
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" disabled={i === 0} onClick={() => setI(i - 1)} data-testid="pw-back" className={`${ghost} disabled:opacity-30`}><ArrowLeft className="h-4 w-4" /> Back</button>
                <button type="button" onClick={toggle} data-testid="pw-pause" className={ghost}>{paused ? <><Play className="h-4 w-4" /> Play</> : <><Pause className="h-4 w-4" /> Pause</>}</button>
                {i < last ? <button type="button" disabled={!canNext} onClick={() => setI(i + 1)} data-testid="pw-next" className={`ml-auto inline-flex items-center gap-1 rounded-full px-6 py-2.5 text-sm font-semibold disabled:opacity-30 disabled:shadow-none transition-transform hover:scale-[1.03] ${gold}`}>Next <ArrowRight className="h-4 w-4" /></button>
                  : <button type="button" disabled={!canNext} onClick={finish} data-testid="pw-finish" className={`ml-auto inline-flex items-center gap-1 rounded-full px-6 py-2.5 text-sm font-semibold disabled:opacity-30 disabled:shadow-none transition-transform hover:scale-[1.03] ${gold}`}>{replay ? "Done" : copy.finish} <ArrowRight className="h-4 w-4" /></button>}
                {(replay || closable) && <button type="button" onClick={close} data-testid="pw-close" aria-label="Close welcome" className="rounded-full border border-white/15 p-2.5"><X className="h-4 w-4" /></button>}
              </div>
            </section>
          </div>
        )}
    </div>
  );
}

export const PartnerWelcome = (p) => <NarratedTour {...p} />;

export const openPartnerWelcome = () => window.dispatchEvent(new Event("tea:partner-welcome"));

/** Partners on the desk: blocks the desktop until the welcome is watched once; replay via openPartnerWelcome(). */
export function PartnerWelcomeGate({ user }) {
  const [mode, setMode] = useState(null);
  const isPartner = user?.role === "partner_user" && !!user?.partner_id && !user?.login_as_by && !user?.preview_by;  // a super admin acting as them never sees or clears their tour
  useEffect(() => {
    if (!isPartner) return undefined;
    apiClient.get("/partner-welcome").then((r) => !r.data.seen && setMode("first")).catch(() => {});
    const on = () => setMode("replay");
    window.addEventListener("tea:partner-welcome", on);
    return () => window.removeEventListener("tea:partner-welcome", on);
  }, [isPartner]);
  if (!mode) return null;
  if (mode === "replay") return <PartnerWelcome replay onDone={() => setMode(null)} onClose={() => setMode(null)} />;
  return <PartnerWelcome onDone={() => apiClient.post("/partner-welcome/seen").finally(() => setMode(null))} />;
}
