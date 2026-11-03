import React, { useLayoutEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { Bed, Building2, Church, GraduationCap, HeartHandshake, Home, KeyRound, Landmark, Phone, PhoneMissed, Stethoscope, User, UserCheck, Users, Utensils, X } from "lucide-react";
import { Medallion, Motes, SunBurst, TypedTitle } from "@/components/clientDemo/exchange/ExchangeIntro";
import { CardFrame, IntakeQueueCard, LifePassCard, ProfileBedCard } from "@/components/clientDemo/exchange/IntakeCards";
import { EarningsCard, PlacementCard, PreCertCard, RosterCard } from "@/components/clientDemo/exchange/CareerCards";
import { CampusPulseCard } from "@/components/clientDemo/exchange/SanctuaryCards";

const LOGO = "/brand/tea-logo-512.png";
const pop = (d = 0) => ({ initial: { opacity: 0, scale: 0.6 }, animate: { opacity: 1, scale: 1 }, transition: { delay: d, type: "spring", stiffness: 260, damping: 18 } });
const TOP = 170;
function Fit({ children, top = TOP, max = 1.5 }) {
  const area = useRef(null);
  const inner = useRef(null);
  const [z, setZ] = useState(1);
  useLayoutEffect(() => {
    const fit = () => { const a = area.current; const i = inner.current; if (a && i) setZ(Math.min(max, a.offsetWidth / i.offsetWidth, a.offsetHeight / i.offsetHeight)); };
    const ro = new ResizeObserver(fit);
    ro.observe(inner.current);
    ro.observe(area.current);
    fit();
    return () => ro.disconnect();
  }, [max]);
  return <div ref={area} className="absolute left-16 right-16 bottom-[var(--cm-safe)] flex items-center justify-center" style={{ top }}><div ref={inner} className="shrink-0" style={{ transform: `scale(${z})` }}>{children}</div></div>;
}
const Wrap = ({ children, cols = 2, top }) => (
  <Fit top={top}><div className={`grid ${cols === 1 ? "grid-cols-1 w-[380px]" : "grid-cols-2 w-[720px]"} gap-5`}>{children}</div></Fit>);
const Card = ({ children, d = 0 }) => <motion.div {...pop(d)} className="w-full">{children}</motion.div>;

function Rejected({ run }) {
  return (
    <CardFrame id={`cm-rejected-${run}`} n="—" title="Job application" Icon={X} active prefix="cm">
      <div className="space-y-2 relative h-40">
        {["Work history", "References", "Address", "Background"].map((x, i) => <div key={x} className="h-3 rounded bg-white/10" style={{ width: `${90 - i * 12}%` }} />)}
        <motion.div initial={{ scale: 3, opacity: 0, rotate: -30 }} animate={{ scale: 1, opacity: 1, rotate: -12 }} transition={{ delay: 0.35, duration: 0.25 }}
          className="absolute right-4 top-10 px-5 py-2 border-4 border-red-500 text-red-500 font-black text-3xl tracking-widest rounded">REJECTED</motion.div>
      </div>
    </CardFrame>
  );
}

function FoodLine() {
  return (
    <div className="absolute inset-x-0 bottom-[var(--cm-safe)] flex flex-col items-center justify-center gap-6" style={{ top: TOP }}>
      <motion.div {...pop()} className="w-24 h-24 rounded-2xl bg-[#1E6F70]/40 border border-[#D4AF37]/50 flex items-center justify-center"><Utensils className="w-12 h-12 text-[#F4D88A]" /></motion.div>
      <div className="flex gap-2">{Array.from({ length: 16 }, (_, i) => <motion.div key={i} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.08 * i }}><User className="w-9 h-9 text-white/70" /></motion.div>)}</div>
      <motion.div {...pop(1.2)} className="font-mono text-[#F4D88A] tracking-[0.3em] uppercase text-sm">142 families waiting · one pantry</motion.div>
    </div>
  );
}

function PhoneScene() {
  return (
    <div className="absolute inset-x-0 bottom-[var(--cm-safe)] flex flex-col items-center justify-center gap-6" style={{ top: TOP }}>
      <motion.div animate={{ rotate: [0, -12, 12, -12, 12, 0] }} transition={{ duration: 0.75, repeat: Infinity, ease: "easeInOut" }}
        className="w-32 h-32 rounded-full bg-red-500/15 border border-red-400/50 flex items-center justify-center"><Phone className="w-16 h-16 text-red-300" /></motion.div>
      <div className="flex gap-3">{[0, 1, 2].map((i) => <motion.div key={i} {...pop(0.6 + i * 0.5)} className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-white/5 border border-white/10 text-white/70 text-sm"><PhoneMissed className="w-4 h-4 text-red-300" /> Missed call</motion.div>)}</div>
    </div>
  );
}

function Alone() {
  return (
    <div className="absolute inset-0 flex items-center justify-center">
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: [0, 1, 0.6] }} transition={{ duration: 3 }} className="flex flex-col items-center gap-3">
        <div className="w-40 h-40 rounded-full" style={{ background: "radial-gradient(circle, rgba(212,175,55,0.18), transparent 70%)" }} />
        <User className="w-14 h-14 text-white/60 -mt-28" />
      </motion.div>
    </div>
  );
}

const NODES = [[Home, "Housing", 18, 28], [Building2, "Employers", 82, 28], [Church, "Churches", 18, 74], [Stethoscope, "Clinics", 82, 74], [Utensils, "Food programs", 50, 88], [Landmark, "Agencies", 50, 12]];
function Network({ dim }) {
  return (
    <div className={`absolute inset-0 ${dim ? "opacity-35" : ""}`}>
      <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" preserveAspectRatio="none">
        {NODES.map(([, n, x, y], i) => <motion.line key={n} x1="50" y1="50" x2={x} y2={y} stroke="#D4AF37" strokeWidth="0.35" style={{ filter: "drop-shadow(0 0 1px #F4D88A)" }}
          initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ delay: 0.3 + i * 0.25, duration: 0.6 }} />)}
      </svg>
      {NODES.map(([Icon, n, x, y], i) => (
        <div key={n} className="absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${x}%`, top: `${y}%` }}>
          <motion.div {...pop(0.2 + i * 0.25)} className="flex flex-col items-center gap-1">
            <div className="w-14 h-14 rounded-xl bg-[#0A0612] border border-[#D4AF37]/60 flex items-center justify-center shadow-[0_0_24px_rgba(212,175,55,0.35)]"><Icon className="w-7 h-7 text-[#F4D88A]" /></div>
            <span className="font-mono text-[11px] uppercase tracking-[0.2em] text-white/80 whitespace-nowrap">{n}</span>
          </motion.div>
        </div>))}
      <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2"><motion.img {...pop(1.8)} src={LOGO} alt="The Exchange Alliance emblem" data-testid="commercial-network-emblem"
        className="w-24 h-24 rounded-full object-contain shadow-[0_0_60px_#D4AF37]" /></div>
    </div>
  );
}

function Crowd() {
  return (
    <div className="flex flex-col items-center gap-4">
      <motion.div {...pop()} className="w-20 h-20 rounded-2xl bg-[#1E6F70]/40 border border-[#D4AF37]/50 flex items-center justify-center"><Church className="w-10 h-10 text-[#F4D88A]" /></motion.div>
      <div className="grid grid-cols-8 gap-2">{Array.from({ length: 24 }, (_, i) => <motion.div key={i} {...pop(0.3 + (i % 8) * 0.06 + Math.floor(i / 8) * 0.25)}><Users className="w-7 h-7 text-[#F4D88A]/80" /></motion.div>)}</div>
    </div>
  );
}

const MILES = [[Landmark, "First bank account"], [UserCheck, "Self-managed"], [Bed, "Own room"], [KeyRound, "Own apartment"], [GraduationCap, "Graduated"]];
function Journey() {
  return (
    <div className="absolute inset-0 flex items-center justify-center px-20">
      <div className="relative w-full flex justify-between">
        <motion.div className="absolute left-8 right-8 top-8 h-1 bg-[#D4AF37] origin-left" initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: 7, ease: "linear" }} />
        {MILES.map(([Icon, label], i) => (
          <motion.div key={label} {...pop(i * 1.6)} className="relative flex flex-col items-center gap-3 w-32">
            <div className="w-16 h-16 rounded-full bg-[#0A0612] border-2 border-[#D4AF37] flex items-center justify-center shadow-[0_0_30px_rgba(212,175,55,0.5)]"><Icon className="w-8 h-8 text-[#F4D88A]" /></div>
            <span className="text-white text-sm font-semibold text-center">{label}</span>
          </motion.div>))}
      </div>
    </div>
  );
}

function Proof({ t }) {
  const rows = [[67.2, "One network."], [69.4, "Three pillars."], [71.6, "Zero silos."]];
  return (
    <>
      <div className="absolute left-[48%] right-10 top-10 bottom-[var(--cm-safe)]"><Network dim /></div>
      <div className="absolute left-20 w-[520px] top-0 bottom-[var(--cm-safe)] flex flex-col justify-center gap-3" data-testid="commercial-proof">
        {rows.filter(([s]) => t >= s).map(([s, x], i) => <div key={x} className="tea-cm-proof" style={{ color: i % 2 ? "#fff" : "#F4D88A" }}>{x}</div>)}
      </div>
    </>
  );
}

const CALL_WORDS = [[105.2, 108.2, "Fund"], [108.6, 111.8, "Hire"], [112, 114.8, "Serve"]];
function CallWord({ t }) {
  const w = CALL_WORDS.find(([a, b]) => t >= a && t < b);
  if (!w) return null;
  const d = w[1] - w[0];
  return (
    <div className="absolute inset-0 flex items-center justify-center" data-testid="commercial-call-word">
      <motion.div key={w[2]} className="tea-cm-word" initial={{ opacity: 0, scale: 0.85 }}
        animate={{ opacity: [0, 1, 1, 0], scale: [0.85, 1.06, 1, 1.12] }} transition={{ duration: d, times: [0, 0.18, 0.75, 1], ease: "easeInOut" }}>{w[2]}</motion.div>
    </div>
  );
}

const Pillar = ({ p }) => (
  <div className="absolute left-14 top-10 tea-cm-pillar z-10" key={p[0]} data-testid="commercial-pillar"><span className="tea-cm-pillar-n">Pillar {p[0]}</span><span className="tea-cm-pillar-t">{p[1]}</span></div>
);

/** One motion-graphic scene on a 1280×720 stage. */
export function MotionScene({ s, t }) {
  const run = s.from;
  const body = {
    cold: <div className="absolute inset-0 flex items-center justify-center px-24">{t > 1.6 && <div className="tea-cm-cold text-center">Every year, thousands fall through the cracks.</div>}</div>,
    intake: <Wrap cols={1}><Card><IntakeQueueCard run={run} active /></Card></Wrap>,
    rejected: <Wrap cols={1}><Card><Rejected run={run} /></Card></Wrap>,
    foodline: <FoodLine />,
    phone: <PhoneScene />,
    alone: <Alone />,
    network: <div className="absolute inset-x-0 top-6 bottom-[var(--cm-safe)]"><Network /></div>,
    logo: <div className="absolute inset-0 flex items-center justify-center"><SunBurst origin={{ x: 640, y: 360 }} /><Medallion logoUrl={LOGO} sweep delay={0} /></div>,
    lifepass: <><div className="absolute inset-x-0 top-10 text-center tea-cm-title !bg-transparent">PACT Life Pass</div><Wrap cols={1}><Card d={0.2}><LifePassCard run={run} active /></Card></Wrap></>,
    housing: <><Pillar p={s.pillar} /><Wrap><Card d={0.2}><ProfileBedCard run={run} active /></Card>
      <Card d={0.5}><div className="h-full flex flex-col items-center justify-center gap-4 rounded-xl border border-[#D4AF37]/40 bg-[#0A0612]/80 p-8">
        <motion.div animate={{ rotate: [0, -20, 0, 90] }} transition={{ delay: 5.5, duration: 1.2 }}><KeyRound className="w-20 h-20 text-[#F4D88A]" /></motion.div>
        <div className="font-mono uppercase tracking-[0.25em] text-white/80 text-sm">Keys handed over · Lease signed</div></div></Card></Wrap></>,
    workforce: <><Pillar p={s.pillar} /><Wrap><Card d={0.2}><PreCertCard run={run} active /></Card><Card d={0.5}><PlacementCard run={run} active /></Card></Wrap></>,
    community: <><Pillar p={s.pillar} /><Wrap><Card d={0.2}><div className="h-full flex items-center justify-center rounded-xl border border-[#D4AF37]/40 bg-[#0A0612]/80 p-6"><Crowd /></div></Card><Card d={0.5}><CampusPulseCard run={run} active /></Card></Wrap></>,
    proof: <Proof t={t} />,
    thrive: <Wrap top={56}><Card d={0.1}><EarningsCard run={run} active /></Card><Card d={0.4}><RosterCard run={run} active /></Card></Wrap>,
    journey: <Journey />,
    call: <><Motes /><div className={`absolute inset-0 flex items-center justify-center transition-opacity duration-500 ${CALL_WORDS.some(([a, b]) => t >= a && t < b - 0.4) ? "opacity-0" : "opacity-40"}`}><HeartHandshake className="w-56 h-56 text-[#D4AF37]" /></div><CallWord t={t} /></>,
    close: <div className="absolute inset-0 flex flex-col items-center justify-center gap-8" data-testid="commercial-close"><Motes /><Medallion logoUrl={LOGO} sweep delay={0} />
      <TypedTitle text="THE EXCHANGE ALLIANCE" testId="commercial-close-title" /><div className="tea-cm-close-s">The infrastructure of human restoration.</div></div>,
    black: null,
  }[s.kind];
  return <div className="absolute inset-0 tea-cm-cut" key={s.from}>{body}{s.tag && <div className="absolute left-14 top-10 tea-cm-tag" data-testid="commercial-tag">{s.tag}</div>}</div>;
}
