import { useEffect, useState } from "react";
import axios from "axios";

const ROOT = process.env.REACT_APP_BACKEND_URL || "";
const src = (p) => (p?.startsWith("/api/") ? `${ROOT}${p}` : p);
export const staffSrc = src;

const FADE = "linear-gradient(to right, transparent, #000 12%, #000 88%, transparent), linear-gradient(to bottom, transparent, #000 6%, #000 82%, transparent)";

/** Headshot: "cover" fills the card; "place" sets the photo's height (zoom × card) and top offset so heads match across cards. */
export function FramedPhoto({ s, testid, className = "" }) {
  const url = src(s.photo);
  const y = s.photo_y ?? 30;
  if (s.photo_fit !== "place") {
    return (
      <div className={`relative overflow-hidden bg-[#0A0612] ${className}`}>
        <img src={url} alt={s.name} loading="lazy" data-testid={testid} style={{ objectPosition: `50% ${y}%` }} className="w-full h-full object-cover" />
      </div>
    );
  }
  return (
    <div className={`relative overflow-hidden bg-[#0A0612] ${className}`}>
      <img src={url} alt="" aria-hidden className="absolute inset-0 w-full h-full object-cover scale-125 blur-2xl" />
      <img src={url} alt={s.name} loading="lazy" data-testid={testid}
        style={{ height: `${(s.photo_zoom || 1) * 100}%`, top: `${y}%`, maskImage: FADE, WebkitMaskImage: FADE, maskComposite: "intersect", WebkitMaskComposite: "source-in" }}
        className="absolute left-1/2 -translate-x-1/2 w-auto max-w-none" />
    </div>
  );
}

const initials = (n) => n.split(/\s+/).filter((w) => /^[A-Z]/.test(w)).slice(0, 2).map((w) => w[0]).join("");

function StaffCard({ s, i }) {
  return (
    <article data-testid={`staff-card-${s.id}`} style={{ animationDelay: `${i * 90}ms` }}
      className="group bg-white border border-[#E8E5DA] hover:border-[#C9A227] transition-colors duration-300 flex flex-col animate-in fade-in slide-in-from-bottom-2 fill-mode-both">
      <div className="aspect-[4/5] bg-[#0A0612] overflow-hidden relative">
        {s.photo ? (
          <FramedPhoto s={s} testid={`staff-photo-${s.id}`} className="w-full h-full transition-transform duration-700 group-hover:scale-[1.03]" />
        ) : (
          <div className="w-full h-full grid place-items-center font-display text-5xl text-[#F4D88A]">{initials(s.name)}</div>
        )}
        <span className="absolute bottom-0 left-0 right-0 h-1 bg-[#C9A227] scale-x-0 group-hover:scale-x-100 origin-left transition-transform duration-500" />
      </div>
      <div className="p-5 flex-1">
        <h3 data-testid={`staff-name-${s.id}`} className="font-display text-xl font-bold text-[#0A0612] leading-tight">{s.name}</h3>
        {s.title && <p data-testid={`staff-title-${s.id}`} className="mt-1 font-mono text-[10px] tracking-[0.18em] uppercase text-[#A8861A]">{s.title}</p>}
        {s.excerpt && <p data-testid={`staff-excerpt-${s.id}`} className="mt-3 text-sm text-[#4B4F56] leading-relaxed">{s.excerpt}</p>}
      </div>
    </article>
  );
}

/** Supporters page · Staff, tier by tier (Project Management Committee first). */
export default function StaffSection() {
  const [data, setData] = useState(null);
  useEffect(() => { axios.get(`${ROOT}/api/site/staff`).then((r) => setData(r.data)).catch(() => setData({ tiers: [], staff: [] })); }, []);
  if (!data?.staff.length) return null;
  return (
    <section data-testid="staff-section" className="px-6 lg:px-10 max-w-7xl mx-auto pb-16">
      {data.tiers.map((t) => {
        const list = data.staff.filter((s) => s.tier === t.key);
        if (!list.length) return null;
        return (
          <div key={t.key} data-testid={`staff-tier-${t.key}`} className="mb-12">
            <div className="flex items-end gap-4 mb-6">
              <div>
                <p className="font-mono text-[10px] tracking-[0.28em] uppercase text-[#C9A227]">Staff</p>
                <h2 className="font-display text-base md:text-lg font-bold text-[#0A0612]">{t.label}</h2>
              </div>
              <div className="h-px flex-1 bg-[#E8E5DA] mb-2" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
              {list.map((s, i) => <StaffCard key={s.id} s={s} i={i} />)}
            </div>
          </div>
        );
      })}
    </section>
  );
}
