import React, { useEffect, useState } from "react";
import { LIFE_LOGO } from "@/lib/assets";
import NexWordmark from "@/components/NexWordmark";
import { Menu, X } from "lucide-react";

const NAV = [
  { label: "Engines", href: "#engines" },
  { label: "Live Demo", href: "#demo" },
  { label: "Case Study", href: "#case-study" },
  { label: "Program", href: "#program" },
  { label: "Pricing", href: "#pricing" },
  { label: "Founder", href: "#founder" },
];

const Header = () => {
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
    window.addEventListener("scroll", onScroll);
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const scrollTo = (href) => (e) => {
    e.preventDefault();
    const el = document.querySelector(href);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    setOpen(false);
  };

  return (
    <header
      data-testid="site-header"
      className={`fixed top-0 inset-x-0 z-50 transition-[background-color,border-color] duration-300 ${
        scrolled ? "bg-[#0B0F19]/90 border-b border-white/10 backdrop-blur-xl" : "bg-transparent border-b border-transparent"
      }`}
    >
      <div className="max-w-[1400px] mx-auto px-6 lg:px-10 h-20 flex items-center justify-between gap-6">
        <a href="#top" data-testid="header-lockup" onClick={scrollTo("#top")} className="flex items-center gap-4 shrink-0">
          <img src={LIFE_LOGO} alt="Learning Institute For Empowerment" className="h-11 w-11 object-contain" />
          <div className="hidden sm:flex items-center gap-4">
            <div className="w-px h-9 bg-nex-border" />
            <div className="flex flex-col leading-tight">
              <NexWordmark size="text-2xl" />
              <span className="mono-body text-[10px] tracking-[0.28em] uppercase text-nex-chrome mt-0.5">
                Custom Business Engines
              </span>
            </div>
          </div>
        </a>

        <nav className="hidden lg:flex items-center gap-8">
          {NAV.map((n) => (
            <a
              key={n.href}
              href={n.href}
              onClick={scrollTo(n.href)}
              data-testid={`nav-${n.label.toLowerCase().replace(/\s/g, "-")}`}
              className="text-sm font-medium text-nex-chrome hover:text-nex-gold transition-colors duration-200"
            >
              {n.label}
            </a>
          ))}
        </nav>

        <div className="flex items-center gap-3">
          <a
            href="#friction-audit"
            onClick={scrollTo("#friction-audit")}
            data-testid="header-cta-audit"
            className="tick-btn-primary text-sm hidden md:inline-flex"
          >
            Start Friction Audit
          </a>
          <button
            data-testid="mobile-menu-toggle"
            onClick={() => setOpen((o) => !o)}
            className="lg:hidden text-nex-silver p-2 border border-white/10 hover:border-nex-gold transition-colors"
            aria-label="menu"
          >
            {open ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>

      {open && (
        <div className="lg:hidden bg-[#0B0F19]/98 border-t border-white/10 backdrop-blur-xl">
          <div className="px-6 py-6 flex flex-col gap-4">
            {NAV.map((n) => (
              <a
                key={n.href}
                href={n.href}
                onClick={scrollTo(n.href)}
                data-testid={`mobile-nav-${n.label.toLowerCase().replace(/\s/g, "-")}`}
                className="text-nex-silver mono-body text-sm tracking-[0.15em] uppercase"
              >
                {n.label}
              </a>
            ))}
            <a
              href="#friction-audit"
              onClick={scrollTo("#friction-audit")}
              data-testid="mobile-cta-audit"
              className="tick-btn-primary text-sm justify-center"
            >
              Start Friction Audit
            </a>
          </div>
        </div>
      )}
    </header>
  );
};

export default Header;
