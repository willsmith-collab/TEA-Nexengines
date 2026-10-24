import React, { useEffect, useRef, useState } from "react";
import axios from "axios";
import { ArrowLeft, ArrowRight, Headphones, Loader2, Pause, Play, Volume2, X } from "lucide-react";
import { MockPortal } from "@/components/portal/welcome/MockPortal";
import { useTourTracking } from "@/components/portal/welcome/useTourTracking";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/re/portal/resident/welcome`;
const gold = "bg-[#d4a017] text-black";

function Start({ d, replay, onStart, onResume, onClose }) {
  const mins = Math.round(d.steps.reduce((n, s) => n + s.text.split(" ").length, 0) / 165);
  const pos = d.video?.position;
  const canResume = pos && (pos.step > 0 || pos.time > 2) && !d.video?.watched_at;
  return (
    <div className="max-w-xl mx-auto space-y-6 pt-10" data-testid="welcome-start">
      <Headphones className="h-9 w-9 text-[#d4a017]" />
      <h1 className="text-4xl sm:text-5xl font-semibold">{replay ? "Your welcome tour" : `Welcome, ${d.first_name}.`}</h1>
      <p className="text-white/70">{replay ? "Watch it again any time you want a refresher." : "Before anything else, take a few minutes with your welcome tour. It shows how your journey starts and where everything lives in your portal."}</p>
      <p className="text-xs text-white/50">About {mins} minutes · turn your sound on</p>
      <div className="flex flex-wrap gap-3">
        {canResume && <button type="button" onClick={() => onResume(pos)} data-testid="welcome-resume" className={`inline-flex items-center gap-2 rounded-md px-5 py-3 font-medium ${gold}`}><Play className="h-4 w-4" /> Resume (step {pos.step + 1})</button>}
        <button type="button" onClick={onStart} data-testid="welcome-play" className={`inline-flex items-center gap-2 rounded-md px-5 py-3 font-medium ${canResume ? "border border-white/20 text-white" : gold}`}><Play className="h-4 w-4" /> {canResume ? "Start over" : "Start the tour"}</button>
        {replay && <button type="button" onClick={onClose} data-testid="welcome-close-start" className="rounded-md border border-white/15 px-4 py-3 text-sm text-white/80">Close</button>}
      </div>
    </div>
  );
}

/** Narrated welcome tour. First time: every step must be heard before moving on. Replay: free to skip and close. */
export function WelcomeTour({ token, replay = false, onDone, onClose }) {
  const [d, setD] = useState(null);
  const [i, setI] = useState(-1);
  const [paused, setPaused] = useState(false);
  const [heard, setHeard] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const audio = useRef(null);
  const fallback = useRef();
  const seekTo = useRef(null);
  useEffect(() => { axios.get(API, { params: { token } }).then((r) => setD(r.data)).catch(() => setError("Couldn't load your welcome tour. Refresh to try again.")); }, [token]);
  const tr = useTourTracking({ token, d, audio, step: i });
  const last = d ? d.steps.length - 1 : 0;
  const markHeard = (n) => setHeard((h) => ({ ...h, [n]: true }));
  const resume = (pos) => { setHeard(Object.fromEntries([...Array(pos.step).keys()].map((n) => [n, true]))); seekTo.current = pos.time || 0; setI(pos.step); };
  const loaded = () => { const a = audio.current; if (a && seekTo.current != null) { a.currentTime = Math.min(seekTo.current, Math.max(0, (a.duration || 0) - 1)); seekTo.current = null; } tr.handlers.onLoadedMetadata(); };
  useEffect(() => {
    const a = audio.current;
    if (i < 0 || !a) return undefined;
    clearTimeout(fallback.current);
    setLoading(true); setPaused(false);
    a.src = `${API}/audio/${i}?token=${encodeURIComponent(token)}`;
    a.play().catch(() => setPaused(true));
    if (i < last) new Audio(`${API}/audio/${i + 1}?token=${encodeURIComponent(token)}`).preload = "auto";
    return () => clearTimeout(fallback.current);
  }, [i]); // eslint-disable-line react-hooks/exhaustive-deps
  const ended = () => { tr.save(); markHeard(i); if (i < last) setTimeout(() => setI((n) => (n === i ? n + 1 : n)), 900); };
  const failed = () => { setLoading(false); fallback.current = setTimeout(() => markHeard(i), Math.max(6000, d.steps[i].text.length * 55)); };
  const toggle = () => { const a = audio.current; if (a.paused) { a.play(); setPaused(false); } else { a.pause(); setPaused(true); } };
  const finish = () => { audio.current?.pause(); tr.save(true); onDone(); };
  if (error) return <p className="text-red-300" data-testid="welcome-error">{error}</p>;
  if (!d) return <div className="flex items-center gap-2 text-white/60"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>;
  const step = d.steps[i];
  const canNext = replay || heard[i];
  return (
    <div data-testid="welcome-tour" className="fixed inset-0 z-50 bg-[#07050d] text-white overflow-y-auto">
      <audio ref={audio} playsInline preload="auto" {...tr.handlers} onLoadedMetadata={loaded} onPlaying={() => setLoading(false)} onEnded={ended} onError={failed} data-testid="welcome-audio" />
      {i < 0 ? <div className="px-5"><Start d={d} replay={replay} onStart={() => setI(0)} onResume={resume} onClose={onClose} /></div> : (
        <div className="min-h-full max-w-5xl mx-auto px-4 py-4 sm:py-8 grid gap-4 sm:gap-8 sm:grid-cols-[minmax(0,380px)_1fr] sm:items-center">
          <div className="h-[46vh] sm:h-[620px] w-full max-w-[380px] mx-auto"><MockPortal step={step} name={d.first_name} /></div>
          <section data-testid="welcome-caption" className="space-y-4 pb-6">
            <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.25em] text-[#d4a017]"><Volume2 className="h-3.5 w-3.5" /> {step.kicker}{loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}</div>
            <h2 className="text-2xl sm:text-3xl font-semibold" data-testid="welcome-step-title">{step.title}</h2>
            <p className="text-sm sm:text-base leading-relaxed text-white/75" data-testid="welcome-step-text">{step.text}</p>
            <div className="flex flex-wrap gap-1.5" data-testid="welcome-dots">{d.steps.map((_, n) => <span key={n} className={`h-1.5 rounded-full transition-[width,background-color] duration-300 ${n === i ? "w-6 bg-[#d4a017]" : heard[n] ? "w-1.5 bg-[#d4a017]/50" : "w-1.5 bg-white/20"}`} />)}</div>
            <div className="text-xs text-white/45" data-testid="welcome-step-count">Step {i + 1} of {d.steps.length}{!canNext && " · listen to continue"}</div>
            <div className="flex items-center gap-2">
              <button type="button" disabled={i === 0} onClick={() => setI(i - 1)} data-testid="welcome-back" className="inline-flex items-center gap-1 rounded-md border border-white/15 px-3 py-2.5 text-sm disabled:opacity-30"><ArrowLeft className="h-4 w-4" /> Back</button>
              <button type="button" onClick={toggle} data-testid="welcome-pause" className="inline-flex items-center gap-1 rounded-md border border-white/15 px-3 py-2.5 text-sm">{paused ? <><Play className="h-4 w-4" /> Play</> : <><Pause className="h-4 w-4" /> Pause</>}</button>
              {i < last ? <button type="button" disabled={!canNext} onClick={() => setI(i + 1)} data-testid="welcome-next" className={`ml-auto inline-flex items-center gap-1 rounded-md px-4 py-2.5 text-sm font-medium disabled:opacity-30 ${gold}`}>Next <ArrowRight className="h-4 w-4" /></button>
                : <button type="button" disabled={!canNext} onClick={finish} data-testid="welcome-finish" className={`ml-auto inline-flex items-center gap-1 rounded-md px-4 py-2.5 text-sm font-medium disabled:opacity-30 ${gold}`}>{replay ? "Done" : "Let's get started"} <ArrowRight className="h-4 w-4" /></button>}
              {replay && <button type="button" onClick={() => { audio.current?.pause(); onClose(); }} data-testid="welcome-close" aria-label="Close tour" className="rounded-md border border-white/15 p-2.5"><X className="h-4 w-4" /></button>}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
