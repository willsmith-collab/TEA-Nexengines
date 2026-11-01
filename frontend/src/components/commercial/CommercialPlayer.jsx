import React, { useEffect, useRef, useState } from "react";
import { Pause, Play, RotateCcw, Volume2, VolumeX } from "lucide-react";
import { TeaLogo } from "@/components/TeaLogo";
import { CAPTIONS, HITS, LENGTH, SCENES, TEXTS } from "./timeline";
import "./commercial.css";

const at = (list, t) => list.filter((x) => t >= x.from && t < x.to);
const MOVES = {
  in: (p) => `scale(${1.04 + p * 0.14})`,
  out: (p) => `scale(${1.2 - p * 0.14})`,
  left: (p) => `scale(1.14) translateX(${3 - p * 6}%)`,
  right: (p) => `scale(1.14) translateX(${-3 + p * 6}%)`,
  slow: (p) => `scale(${1.02 + p * 0.08}) translateY(${-p * 2}%)`,
};

function Scene({ s, t }) {
  if (s.kind === "black") return <div className="absolute inset-0 bg-black" />;
  if (s.kind === "brand") return <div className="absolute inset-0 tea-cm-brandbg" />;
  const p = Math.min(1, Math.max(0, (t - s.from) / (s.to - s.from)));
  return (
    <div className="absolute inset-0 overflow-hidden tea-cm-cut" key={s.from}>
      <img src={s.img} alt="" draggable={false} className="absolute inset-0 w-full h-full object-cover will-change-transform"
        style={{ transform: MOVES[s.move](s.fast ? Math.min(1, p * 1.6) : p), filter: s.dim ? "saturate(0.6) brightness(0.75)" : undefined }} />
      <div className="absolute inset-0 bg-gradient-to-t from-[#0A0612]/85 via-transparent to-[#0A0612]/40" />
      {s.tag && <div className="absolute left-[5%] top-[7%] tea-cm-tag">{s.tag}</div>}
      {s.pillar && <div className="absolute left-[5%] top-[8%] tea-cm-pillar" key={s.pillar[0]}>
        <span className="tea-cm-pillar-n">Pillar {s.pillar[0]}</span><span className="tea-cm-pillar-t">{s.pillar[1]}</span></div>}
    </div>
  );
}

function Lines({ t }) {
  return at(TEXTS, t).map((x) => {
    if (x.kind === "logo") return <div key="logo" className="absolute inset-0 flex items-center justify-center tea-cm-logo"><TeaLogo size={180} testid="commercial-logo" /></div>;
    if (x.kind === "close") return (
      <div key="close" className="absolute inset-0 flex flex-col items-center justify-center gap-4 bg-[#0A0612]/70 tea-cm-fade" data-testid="commercial-close">
        <TeaLogo size={140} testid="commercial-close-logo" />
        <div className="tea-cm-close-t">The Exchange Alliance</div>
        <div className="tea-cm-close-s">The infrastructure of human restoration.</div>
      </div>);
    if (x.style === "proof") return <div key={x.text} className="absolute left-[8%] tea-cm-proof" style={{ top: `${24 + x.row * 18}%` }}>{x.text}</div>;
    return (
      <div key={x.text} className={`absolute inset-0 flex flex-col items-center justify-center text-center px-[8%] ${x.style === "cold" ? "tea-cm-cold" : "tea-cm-title"}`}>
        <div>{x.text}</div>{x.sub && <div className="tea-cm-sub">{x.sub}</div>}
      </div>);
  });
}

export default function CommercialPlayer({ autoPlay = false }) {
  const audio = useRef(null);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    let raf;
    const tick = () => { if (audio.current) setT(audio.current.currentTime); raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);
  useEffect(() => { if (autoPlay) play(); }, [autoPlay]); // eslint-disable-line react-hooks/exhaustive-deps

  const play = () => { setStarted(true); audio.current?.play().then(() => setPlaying(true)).catch(() => setPlaying(false)); };
  const pause = () => { audio.current?.pause(); setPlaying(false); };
  const restart = () => { if (audio.current) audio.current.currentTime = 0; play(); };
  const hit = HITS.some((h) => t >= h && t < h + 0.14);
  const cap = at(CAPTIONS, t)[0];

  return (
    <div data-testid="commercial-player" className="relative w-full aspect-video overflow-hidden rounded-2xl bg-black select-none shadow-2xl shadow-[#D4AF37]/10 ring-1 ring-[#D4AF37]/30">
      <audio ref={audio} src="/commercial/soundtrack.mp3" preload="auto" muted={muted} onEnded={() => setPlaying(false)} data-testid="commercial-audio" />
      <div className={`absolute inset-0 ${hit ? "tea-cm-shake" : ""}`}>
        {at(SCENES, t).map((s) => <Scene key={s.from} s={s} t={t} />)}
        <Lines t={t} />
        {cap && <div key={cap.from} className={`absolute inset-x-[6%] ${cap.big ? "top-1/2 -translate-y-1/2 tea-cm-call" : "bottom-[12%] tea-cm-cap"}`} data-testid="commercial-caption">{cap.text}</div>}
        {hit && <div className="absolute inset-0 bg-white/25 pointer-events-none" />}
      </div>
      {!started && (
        <button type="button" onClick={play} data-testid="commercial-play-start" className="absolute inset-0 flex flex-col items-center justify-center gap-5 bg-[#0A0612] tea-cm-poster">
          <TeaLogo size={96} testid="commercial-poster-logo" />
          <span className="inline-flex items-center gap-3 rounded-full bg-[#D4AF37] text-[#0A0612] px-7 py-3 font-semibold hover:bg-[#F4D88A] transition-colors"><Play className="h-5 w-5 fill-current" /> Play the commercial · 2:00</span>
          <span className="font-mono text-[10px] tracking-[0.3em] uppercase text-[#F4D88A]/70">Sound on</span>
        </button>)}
      {started && (
        <div className="absolute inset-x-0 bottom-0 p-3 flex items-center gap-3 bg-gradient-to-t from-black/80 to-transparent opacity-80 hover:opacity-100 transition-opacity">
          <button type="button" onClick={playing ? pause : play} data-testid="commercial-toggle" className="text-[#F4D88A]">{playing ? <Pause className="h-5 w-5" /> : <Play className="h-5 w-5" />}</button>
          <button type="button" onClick={restart} data-testid="commercial-restart" className="text-[#F4D88A]"><RotateCcw className="h-4 w-4" /></button>
          <div className="flex-1 h-1 bg-white/15 rounded-full overflow-hidden"><div className="h-full bg-[#D4AF37]" style={{ width: `${(t / LENGTH) * 100}%` }} data-testid="commercial-progress" /></div>
          <span className="font-mono text-[10px] text-white/70" data-testid="commercial-time">{Math.floor(t / 60)}:{String(Math.floor(t % 60)).padStart(2, "0")}</span>
          <button type="button" onClick={() => setMuted((m) => !m)} data-testid="commercial-mute" className="text-[#F4D88A]">{muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}</button>
        </div>)}
    </div>
  );
}
