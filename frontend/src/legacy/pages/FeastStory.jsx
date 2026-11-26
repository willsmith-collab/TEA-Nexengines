import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { FEAST_CHAPTERS, FEAST_PHOTOS } from "./feastStory";

const fade = { initial: { opacity: 0, y: 24 }, whileInView: { opacity: 1, y: 0 }, viewport: { once: true, margin: "-80px" }, transition: { duration: 0.7, ease: "easeOut" } };

function Photo({ p, onOpen, lead }) {
  return (
    <motion.figure {...fade} className={lead ? "md:col-span-2" : ""} data-testid={`feast-photo-${p.n}`}>
      <button type="button" onClick={() => onOpen(p.n)} className="group block w-full overflow-hidden bg-white/5" data-testid={`feast-photo-open-${p.n}`}>
        <img src={p.src} alt={p.caption} loading="lazy" className={`w-full ${lead ? "h-[420px] md:h-[560px] object-cover" : "h-auto"} transition-transform duration-700 group-hover:scale-[1.03]`} />
      </button>
      <figcaption className="mt-3 flex gap-3 text-[15px] leading-relaxed text-white/75">
        <span className="font-mono text-[10px] tracking-[0.2em] text-[#F4D88A]/70 pt-1.5 shrink-0">{String(p.n).padStart(2, "0")}</span>
        <span>{p.caption}</span>
      </figcaption>
    </motion.figure>
  );
}

function Chapter({ c, onOpen }) {
  return (
    <div className="grid lg:grid-cols-12 gap-10 lg:gap-16 py-16 md:py-24 border-t border-white/10" data-testid={`feast-chapter-${c.n}`}>
      <motion.div {...fade} className="lg:col-span-4">
        <div className="lg:sticky lg:top-28">
          <div className="font-mono text-[11px] tracking-[0.3em] uppercase text-[#F4D88A]">Chapter {c.n}</div>
          <h3 className="font-display text-3xl md:text-4xl font-bold tracking-tight mt-3">{c.title}</h3>
          <p className="mt-4 text-white/60 text-lg leading-relaxed max-w-sm">{c.intro}</p>
        </div>
      </motion.div>
      <div className="lg:col-span-8 grid md:grid-cols-2 gap-x-8 gap-y-12 items-start">
        {c.photos.map((p, i) => <Photo key={p.n} p={p} onOpen={onOpen} lead={i === 0 && c.photos.length % 2 === 1} />)}
      </div>
    </div>
  );
}

function Lightbox({ n, setN }) {
  const i = FEAST_PHOTOS.findIndex((p) => p.n === n);
  const p = FEAST_PHOTOS[i];
  const go = (d) => setN(FEAST_PHOTOS[(i + d + FEAST_PHOTOS.length) % FEAST_PHOTOS.length].n);
  useEffect(() => {
    const k = (e) => { if (e.key === "Escape") setN(null); if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });
  const btn = "absolute top-1/2 -translate-y-1/2 h-12 w-12 grid place-items-center rounded-full bg-white/10 hover:bg-white/20 text-white transition-colors";
  return (
    <div className="fixed inset-0 z-[100] bg-black/95 flex flex-col items-center justify-center p-4 md:p-10" onClick={() => setN(null)} data-testid="feast-lightbox">
      <button type="button" className="absolute top-5 right-5 text-white/70 hover:text-white" onClick={() => setN(null)} data-testid="feast-lightbox-close"><X className="h-7 w-7" /></button>
      <img src={p.src} alt={p.caption} className="max-h-[78vh] max-w-full object-contain" onClick={(e) => e.stopPropagation()} />
      <p className="mt-5 max-w-2xl text-center text-white/80 leading-relaxed" data-testid="feast-lightbox-caption">
        <span className="font-mono text-[10px] tracking-[0.2em] text-[#F4D88A] mr-3">{i + 1} / {FEAST_PHOTOS.length}</span>{p.caption}
      </p>
      <button type="button" className={`${btn} left-3 md:left-8`} onClick={(e) => { e.stopPropagation(); go(-1); }} data-testid="feast-lightbox-prev"><ChevronLeft /></button>
      <button type="button" className={`${btn} right-3 md:right-8`} onClick={(e) => { e.stopPropagation(); go(1); }} data-testid="feast-lightbox-next"><ChevronRight /></button>
    </div>
  );
}

export default function FeastStory() {
  const [open, setOpen] = useState(null);
  const hero = FEAST_PHOTOS[23];
  return (
    <section className="bg-[#0A0612] text-white" data-testid="feast-story">
      <div className="relative h-[70vh] min-h-[480px] overflow-hidden">
        <img src={hero.src} alt="The Good Samaritan Feast dining room" className="absolute inset-0 w-full h-full object-cover opacity-50" />
        <div className="absolute inset-0 bg-gradient-to-t from-[#0A0612] via-[#0A0612]/40 to-transparent" />
        <motion.div {...fade} className="relative h-full mx-auto max-w-[1400px] px-6 md:px-12 lg:px-24 flex flex-col justify-end pb-16">
          <div className="font-mono text-[10px] tracking-[0.3em] uppercase text-[#F4D88A] mb-4">Impact in Person · Thanksgiving Day 2026</div>
          <h2 className="font-display text-4xl sm:text-5xl lg:text-6xl font-bold tracking-tight leading-[1.05] max-w-4xl" data-testid="feast-story-title">
            The Campus Wide Good Samaritan Feast
          </h2>
          <p className="mt-5 text-lg md:text-xl text-white/75 max-w-2xl leading-relaxed">
            Hosted by The House of Blues. One day, one table, one campus. The numbers above tell you what we do. This is who we do it with.
          </p>
        </motion.div>
      </div>
      <div className="mx-auto max-w-[1400px] px-6 md:px-12 lg:px-24 pb-20">
        {FEAST_CHAPTERS.map((c) => <Chapter key={c.n} c={c} onOpen={setOpen} />)}
        <motion.p {...fade} className="border-t border-white/10 pt-16 font-display text-2xl md:text-3xl text-center text-white/85 max-w-3xl mx-auto leading-snug" data-testid="feast-story-thanks">
          With deep gratitude to <span className="text-[#F4D88A]">The House of Blues</span> for opening its doors, and to every volunteer, partner and resident who made this table full.
        </motion.p>
      </div>
      {open !== null && <Lightbox n={open} setN={setOpen} />}
    </section>
  );
}
