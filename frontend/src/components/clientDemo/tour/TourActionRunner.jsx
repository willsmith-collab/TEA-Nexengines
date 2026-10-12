import { useEffect, useRef } from "react";
import { useGuidedTour } from "@/lib/guidedTour";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const q = (tid) => document.querySelector(`[data-testid="${tid}"]`);

// Animated "ghost cursor" that glides to each element the tour presses, then ripples.
let cursorEl = null;
const ensureCursor = () => {
  if (cursorEl && document.body.contains(cursorEl)) return cursorEl;
  cursorEl = document.createElement("div");
  cursorEl.setAttribute("data-testid", "demo-tour-cursor");
  cursorEl.style.cssText = "position:fixed;left:50vw;top:60vh;z-index:9999;pointer-events:none;opacity:0;transition:left .55s cubic-bezier(.2,.8,.2,1),top .55s cubic-bezier(.2,.8,.2,1),opacity .25s;";
  cursorEl.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24" style="filter:drop-shadow(0 0 8px rgba(34,211,238,.9))"><path d="M4 2l16 9-7 2-3 7z" fill="#fff" stroke="#22d3ee" stroke-width="1.5" stroke-linejoin="round"/></svg>';
  document.body.appendChild(cursorEl);
  return cursorEl;
};
const ripple = (x, y) => {
  const r = document.createElement("div");
  r.setAttribute("data-testid", "demo-tour-ripple");
  r.style.cssText = `position:fixed;left:${x - 22}px;top:${y - 22}px;width:44px;height:44px;border-radius:9999px;border:2px solid rgba(34,211,238,.9);box-shadow:0 0 18px rgba(34,211,238,.6);z-index:9998;pointer-events:none;transform:scale(.3);opacity:1;transition:transform .6s ease-out,opacity .6s ease-out;`;
  document.body.appendChild(r);
  requestAnimationFrame(() => { r.style.transform = "scale(1.8)"; r.style.opacity = "0"; });
  setTimeout(() => r.remove(), 700);
};
const hideCursor = () => { if (cursorEl) cursorEl.style.opacity = "0"; };

const click = async (tid) => {
  const el = q(tid);
  if (!el || el.disabled) return false;
  el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  await wait(250);
  const b = el.getBoundingClientRect();
  const x = b.left + b.width / 2;
  const y = b.top + b.height / 2;
  const c = ensureCursor();
  c.style.opacity = "1";
  c.style.left = `${x - 4}px`;
  c.style.top = `${y - 2}px`;
  await wait(600);
  ripple(x, y);
  el.click();
  await wait(150);
  return true;
};

const runCard = (tid, delay = 1800) => async () => { await wait(delay); await click(tid); };

const resolveAction = (a) => (a && a.startsWith("run:") ? runCard(a.slice(4)) : null);

// Lives inside <GuidedTourProvider>; fires each beat's action once per tour run.
export default function TourActionRunner({ onReset }) {
  const { isActive, current } = useGuidedTour();
  const ran = useRef(new Set());
  const wasActive = useRef(false);

  useEffect(() => {
    if (isActive && !wasActive.current) {
      ran.current = new Set();
      onReset?.();
    }
    if (!isActive) hideCursor();
    wasActive.current = isActive;
  }, [isActive, onReset]);

  useEffect(() => {
    hideCursor();
    const action = isActive && current?.action;
    const fn = action && resolveAction(action);
    if (!fn || ran.current.has(current.id)) return;
    ran.current.add(current.id);
    fn().then(() => setTimeout(hideCursor, 900));
  }, [isActive, current]);

  return null;
}
