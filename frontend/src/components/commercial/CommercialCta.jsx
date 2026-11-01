import React, { lazy, Suspense, useEffect, useState } from "react";
import { Play, X } from "lucide-react";

const CommercialPlayer = lazy(() => import("./CommercialPlayer"));

/** "Watch the commercial" CTA: opens the 2-minute commercial inline, right under the hero buttons. #commercial opens it too. */
export function CommercialCta({ className, style, source = "hero" }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const check = () => { if (window.location.hash === "#commercial") setOpen(true); };
    check();
    window.addEventListener("hashchange", check);
    return () => window.removeEventListener("hashchange", check);
  }, []);
  useEffect(() => { if (open) document.getElementById("commercial")?.scrollIntoView({ behavior: "smooth", block: "center" }); }, [open]);
  return (
    <>
      <button type="button" onClick={() => setOpen((o) => !o)} data-testid={`${source}-commercial-cta`} className={className} style={style}>
        {open ? <X className="h-4 w-4" /> : <Play className="h-4 w-4 fill-current" />} {open ? "Close the commercial" : "Watch the commercial"}
      </button>
      {open && (
        <div id="commercial" style={{ order: 99 }} className="basis-full w-full max-w-5xl mt-4" data-testid={`${source}-commercial-inline`}>
          <Suspense fallback={<div className="w-full aspect-video rounded-2xl bg-[#0A0612] animate-pulse" />}>
            <CommercialPlayer autoPlay />
          </Suspense>
        </div>)}
    </>
  );
}
