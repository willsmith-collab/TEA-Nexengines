import React from "react";
import { motion } from "framer-motion";
import { AlertTriangle, BadgeCheck, Banknote, Brain, Briefcase, CheckCircle2, Clock, CreditCard, FlaskConical, GraduationCap, HardHat, HeartPulse, Home, KeyRound, Landmark, PiggyBank, Scale, ShieldCheck, Sparkles, Users, Wrench } from "lucide-react";
import { Cover, CountUp, Glow, Mission, pop, up } from "@/components/nds/partnerWelcome/PartnerScenes";

const Reset = () => (
  <div className="h-full flex flex-col justify-center gap-4">
    {["Just another program", "Charity", "A holding cell"].map((t, n) => (
      <motion.div key={t} {...up(0.2 + n * 0.35)} className="relative text-2xl sm:text-3xl font-semibold text-white/40 w-fit">{t}
        <motion.span className="absolute left-0 top-1/2 h-[3px] bg-red-400" initial={{ width: 0 }} animate={{ width: "100%" }} transition={{ delay: 0.6 + n * 0.35, duration: 0.4 }} /></motion.div>))}
    <motion.div {...pop(1.8)} className="mt-3 rounded-2xl bg-gradient-to-r from-[#d4a017] to-[#f0d27a] text-black px-5 py-4 text-2xl font-bold">A launchpad.</motion.div>
  </div>
);

const ROOF = [["Housing", Home], ["Clinical support", HeartPulse], ["Legal advocacy", Scale], ["Trade pathways", HardHat]];
const Network = () => (
  <div className="h-full flex flex-col justify-center gap-3">
    <motion.div {...pop(0.1)} className="mx-auto w-0 h-0 border-l-[120px] border-r-[120px] border-b-[60px] border-l-transparent border-r-transparent border-b-[#d4a017]/70" />
    <div className="grid grid-cols-2 gap-2.5">{ROOF.map(([l, Icon], n) => (
      <motion.div key={l} {...up(0.4 + n * 0.25)}><Glow className="p-4 flex items-center gap-2.5"><Icon className="h-5 w-5 text-[#d4a017]" /><span className="text-sm font-medium">{l}</span></Glow></motion.div>))}</div>
    <motion.div {...up(1.5)} className="text-center text-[11px] uppercase tracking-[0.3em] text-white/50">All under one roof</motion.div>
  </div>
);

const Value = () => (
  <div className="h-full grid place-items-center text-center">
    <div className="space-y-3">
      <motion.div {...up(0.1)} className="text-[11px] uppercase tracking-[0.3em] text-white/50">Your C2C seat · per year</motion.div>
      <motion.div {...pop(0.3)} className="text-6xl sm:text-7xl font-black text-[#f0d27a] tabular-nums drop-shadow-[0_0_30px_rgba(212,160,23,0.5)]"><CountUp to={45000} prefix="$" /></motion.div>
      <div className="flex flex-wrap justify-center gap-2 pt-2">{["Resources", "Protections", "Mentorship"].map((t, n) => <motion.span key={t} {...up(1 + n * 0.2)} className="rounded-full border border-white/15 px-3 py-1 text-xs">{t}</motion.span>)}</div>
    </div>
  </div>
);

const DAY = [["6:00", "Rise & ready"], ["8:00", "Trade training"], ["12:00", "Work hours"], ["17:00", "Peer recovery"], ["19:00", "Life skills"], ["22:00", "Rest"]];
const Immersion = () => (
  <div className="h-full flex flex-col justify-center gap-2">
    <motion.div {...pop(0.1)} className="text-4xl font-black text-[#f0d27a]">6 <span className="text-white/40 text-2xl">to</span> 10</motion.div>
    {DAY.map(([t, l], n) => (
      <motion.div key={t} {...up(0.3 + n * 0.22)} className="flex items-center gap-3"><span className="font-mono text-xs text-[#d4a017] w-12">{t}</span>
        <div className="flex-1 h-9 rounded-lg bg-white/[0.05] border border-white/10 flex items-center px-3 text-sm">{l}</div></motion.div>))}
  </div>
);

const Certs = () => (
  <div className="h-full flex flex-col justify-center gap-4">
    <div className="grid grid-cols-2 gap-3">{[["NCCER Core", BadgeCheck], ["OSHA-10", ShieldCheck]].map(([l, Icon], n) => (
      <motion.div key={l} {...pop(0.2 + n * 0.3)}><Glow className="p-5 text-center"><Icon className="h-10 w-10 mx-auto text-[#d4a017]" /><div className="mt-2 font-bold">{l}</div><div className="text-[10px] uppercase tracking-[0.2em] text-white/40">Certification</div></Glow></motion.div>))}</div>
    <motion.div {...up(1)}><Glow className="p-4 flex items-center gap-3"><Wrench className="h-5 w-5 text-teal-300" /><span className="text-sm">Hands-on trade training</span></Glow></motion.div>
    <motion.div {...up(1.3)}><Glow className="p-4 flex items-center gap-3"><Briefcase className="h-5 w-5 text-teal-300" /><span className="text-sm">Direct job placement with trade partners</span></Glow></motion.div>
  </div>
);

const Wealth = () => (
  <div className="h-full flex flex-col justify-center gap-4">
    <div className="flex items-end gap-2 h-44">{[20, 32, 45, 58, 72, 88].map((h, n) => (
      <motion.div key={h} className="flex-1 rounded-t-lg bg-gradient-to-t from-[#7a5a08] to-[#f0d27a]" initial={{ height: 0 }} animate={{ height: `${h}%` }} transition={{ delay: 0.2 + n * 0.18, duration: 0.6 }} />))}</div>
    <motion.div {...up(1.3)} className="flex items-center justify-between"><span className="flex items-center gap-2 text-sm text-white/70"><PiggyBank className="h-5 w-5 text-teal-300" /> Your savings</span><span className="text-[10px] uppercase tracking-[0.2em] text-white/40">sample</span></motion.div>
    <motion.div {...up(1.6)}><Glow className="p-3 text-xs text-white/70 flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-[#d4a017]" /> Automatic guardrails move part of every paycheck into savings</Glow></motion.div>
  </div>
);

const WINS = [["Trade credentials", GraduationCap], ["Savings in the bank", Banknote], ["Restored credit", CreditCard], ["Your own place", KeyRound]];
const Graduate = () => (
  <div className="h-full flex flex-col justify-center gap-2.5">{WINS.map(([l, Icon], n) => (
    <motion.div key={l} {...up(0.2 + n * 0.4)}><Glow className="p-4 flex items-center gap-3"><span className="grid place-items-center h-10 w-10 rounded-xl bg-[#d4a017]/15"><Icon className="h-5 w-5 text-[#f0d27a]" /></span><span className="font-medium">{l}</span><CheckCircle2 className="ml-auto h-5 w-5 text-teal-300" /></Glow></motion.div>))}
  </div>
);

const Sanctuary = () => (
  <div className="h-full flex flex-col justify-center gap-3">
    {[["One-Hour Rule", "Answer staff check-ins within 60 minutes", Clock], ["NCN system", "Clear notices keep everyone accountable", AlertTriangle], ["Sanctuary standard", "Clean, safe, structured, respectful", Home]].map(([t, s, Icon], n) => (
      <motion.div key={t} {...up(0.2 + n * 0.4)}><Glow className="p-4 flex items-start gap-3"><Icon className="h-5 w-5 text-[#d4a017] mt-0.5" /><div><div className="font-semibold">{t}</div><div className="text-xs text-white/60">{s}</div></div></Glow></motion.div>))}
  </div>
);

const TEAM = [["Clinical", HeartPulse], ["Mental health", Brain], ["Life skills", Sparkles], ["Legal advocacy", Landmark], ["Benefits", ShieldCheck], ["Peers", Users]];
const Pmc = () => (
  <div className="h-full grid place-items-center">
    <div className="grid grid-cols-3 gap-2.5 w-full">{TEAM.map(([l, Icon], n) => (
      <motion.div key={l} {...pop(0.2 + n * 0.15)}><Glow className="p-3 text-center aspect-square flex flex-col items-center justify-center gap-1.5"><Icon className="h-6 w-6 text-[#d4a017]" /><span className="text-[11px] leading-tight">{l}</span></Glow></motion.div>))}</div>
    <motion.div {...up(1.3)} className="text-[11px] uppercase tracking-[0.3em] text-white/50">Your PMC team has your back</motion.div>
  </div>
);

const PILLARS = ["Housing", "Career placement", "Clinical wellness", "Financial literacy", "Credit restoration", "Peer mentorship"];
const Pillars = () => (
  <div className="h-full flex flex-col justify-center gap-4">
    <div className="grid grid-cols-2 gap-2">{PILLARS.map((l, n) => <motion.div key={l} {...up(0.15 + n * 0.15)} className="rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2.5 text-sm">{l}</motion.div>)}</div>
    <motion.div {...pop(1.2)} className="flex items-center gap-4"><span className="text-5xl font-black text-teal-300 tabular-nums"><CountUp to={80} suffix="%" /></span><span className="text-xs text-white/60 leading-snug">our long-term success &amp; retention goal</span></motion.div>
  </div>
);

const EXPECT = [["$300 / week program fee", "$175 housing + $125 case management", Banknote], ["Earn at least $300 / week", "Paycheck savings, up to $500, go into protected savings", PiggyBank],
  ["One-Hour Rule", "Answer staff check-ins within an hour", Clock], ["6-to-10 daily schedule", "Training, work, recovery, life skills", HardHat],
  ["NCN accountability", "$10 restitution each · repeated NCNs → PMC review", AlertTriangle], ["Unannounced testing", "Drug & alcohol tests at any time", FlaskConical],
  ["Records consent", "Shared with the agencies working for you", ShieldCheck]];
const Expect = () => (
  <div className="h-full flex flex-col justify-center gap-1 sm:gap-1.5 pt-3">
    <motion.div {...up(0)} className="text-[10px] uppercase tracking-[0.25em] text-[#d4a017] pb-1">Know before you say yes</motion.div>
    {EXPECT.map(([t, s, Icon], n) => (
      <motion.div key={t} {...up(0.15 + n * 0.25)} className="flex items-start gap-2.5 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-1.5 sm:py-2">
        <Icon className="h-4 w-4 text-[#d4a017] mt-0.5 shrink-0" /><div className="min-w-0"><div className="text-sm font-semibold leading-tight">{t}</div><div className="hidden sm:block text-[11px] text-white/55 leading-snug">{s}</div></div>
      </motion.div>))}
  </div>
);

const MAP = { reset: Reset, mission: Mission, network: Network, value: Value, immersion: Immersion, certs: Certs, wealth: Wealth, graduate: Graduate, sanctuary: Sanctuary, pmc: Pmc, pillars: Pillars, expect: Expect };

/** Animated visual for one prospective-resident welcome step. */
export function ProspectScene({ step, name }) {
  const Comp = MAP[step.scene];
  return (
    <div data-testid={`rw-scene-${step.scene}`} className="relative h-full overflow-y-auto overflow-x-hidden rounded-3xl border border-white/10 bg-[#0b0814]/80 p-5 sm:p-7 shadow-2xl">
      {step.scene !== "expect" && <span className="absolute right-4 top-3 z-20 text-[9px] uppercase tracking-[0.25em] text-white/30">The Exchange Alliance</span>}
      {step.scene === "cover" || step.scene === "finale" ? <Cover name={name} finale={step.scene === "finale"} kicker="Your fresh start" finaleKicker="Welcome home" /> : <Comp />}
    </div>
  );
}

export const PROSPECT_COPY = {
  kicker: "Your welcome", title: (d) => <>Welcome{d.first_name && d.first_name !== "there" ? <>, <span className="bg-gradient-to-r from-[#f0d27a] to-[#d4a017] bg-clip-text text-transparent">{d.first_name}</span></> : ""}. This is your reset.</>,
  replayTitle: "Resident welcome", text: "In a few minutes you'll see who we are, how the C2C journey works, and exactly what we expect, so you can make an informed decision.",
  finish: "I've watched it",
};
