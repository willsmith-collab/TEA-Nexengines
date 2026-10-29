import React from "react";
import { motion } from "framer-motion";

const GRAIN = "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url(%23n)' opacity='0.5'/></svg>\")";

/** Cinematic backdrop: drifting light fields tinted per segment, film grain, vignette and letterbox edges. */
export default function Stage({ hue = "#d4a017", children }) {
  return (
    <div className="absolute inset-0 overflow-hidden bg-[#04060c]">
      {[[hue, "-10%", "-10%", 0], ["#1e3a8a", "55%", "40%", 6], [hue, "70%", "-20%", 12]].map(([c, x, y, d], i) => (
        <motion.div key={i} className="absolute w-[70vw] h-[70vw] rounded-full" style={{ left: x, top: y, background: `radial-gradient(circle, ${c}${i === 1 ? "40" : "2e"}, transparent 60%)`, filter: "blur(60px)" }}
          animate={{ x: [0, 80, -40, 0], y: [0, -60, 40, 0], scale: [1, 1.15, 0.95, 1] }} transition={{ duration: 28 + d, repeat: Infinity, ease: "easeInOut" }} />
      ))}
      <div className="absolute inset-0" style={{ backgroundImage: "linear-gradient(rgba(255,255,255,0.025) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px)", backgroundSize: "80px 80px", maskImage: "radial-gradient(ellipse at center, black 30%, transparent 75%)" }} />
      <div className="absolute inset-0 pointer-events-none mix-blend-overlay opacity-[0.18]" style={{ backgroundImage: GRAIN }} />
      <div className="absolute inset-0 pointer-events-none" style={{ background: "radial-gradient(ellipse at center, transparent 45%, rgba(0,0,0,0.75) 100%)" }} />
      <div className="absolute inset-x-0 top-0 h-[4vh] bg-black pointer-events-none" />
      <div className="absolute inset-x-0 bottom-0 h-[4vh] bg-black pointer-events-none" />
      {children}
    </div>
  );
}
