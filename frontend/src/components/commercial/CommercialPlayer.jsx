import React, { useEffect, useRef, useState } from "react";
import { Pause, Play, RotateCcw, Volume2, VolumeX } from "lucide-react";
import { TeaLogo } from "@/components/TeaLogo";
import { CAPTIONS, HITS, LENGTH, SCENES } from "./timeline";
import { MotionScene } from "./MotionScenes";
import "./commercial.css";

const at = (list, t) => list.filter((x) => t >= x.from && t < x.to);
const W = 1280;

function useStageScale(ref) {
  const [k, setK] = useState(1);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setK(e.contentRect.width / W));
    if (ref.current) ro.observe(ref.current);
    return () => ro.disconnect();
  }, [ref]);
  return k;
}

export default function CommercialPlayer({ autoPlay = false, onEnded }) {
  const audio = useRef(null);
  const box = useRef(null);
  const k = useStageScale(box);
  const [src, setSrc] = useState(null);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    const api = `${process.env.REACT_APP_BACKEND_URL}/api/public/commercial`;
    fetch(api).then((r) => r.json()).then((d) => setSrc(d.custom ? `${api}/soundtrack.mp3?v=${d.voice}` : "/commercial/soundtrack.mp3"))
      .catch(() => setSrc("/commercial/soundtrack.mp3"));
  }, []);

  useEffect(() => {
    let raf;
    const tick = () => { if (audio.current) setT(audio.current.currentTime); raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);
  useEffect(() => { if (autoPlay && src) play(); }, [autoPlay, src]); // eslint-disable-line react-hooks/exhaustive-deps

  const play = () => { setStarted(true); audio.current?.play().then(() => setPlaying(true)).catch(() => setPlaying(false)); };
  const pause = () => { audio.current?.pause(); setPlaying(false); };
  const restart = () => { if (audio.current) audio.current.currentTime = 0; play(); };
  const hit = HITS.some((h) => t >= h && t < h + 0.14);
  const cap = at(CAPTIONS, t)[0];
  const dark = t < 20 || t >= 119.6;

  return (
    <div ref={box} data-testid="commercial-player" className="relative w-full aspect-video overflow-hidden rounded-2xl bg-black select-none shadow-2xl shadow-[#D4AF37]/10 ring-1 ring-[#D4AF37]/30">
      {src && <audio ref={audio} src={src} preload="auto" muted={muted} onEnded={() => { setPlaying(false); onEnded?.(); }} data-testid="commercial-audio" />}
      <div className={`absolute inset-0 ${dark ? "bg-black" : "tea-cm-brandbg"}`} />
      <div className={`absolute left-0 top-0 origin-top-left ${hit ? "tea-cm-shake" : ""}`} style={{ width: W, height: 720, transform: `scale(${k})` }}>
        {started && at(SCENES, t).map((s) => <MotionScene key={s.from} s={s} t={t} />)}
        {cap && <div key={cap.from} className={`absolute inset-x-16 ${cap.big ? "top-1/2 -translate-y-1/2 tea-cm-call" : "bottom-20 tea-cm-cap"}`} data-testid="commercial-caption">{cap.text}</div>}
      </div>
      {hit && <div className="absolute inset-0 bg-white/20 pointer-events-none" />}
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
