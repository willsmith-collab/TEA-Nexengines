import { useEffect, useRef } from "react";

// One shared "go back" stack for phone screens: swipe right from the left edge (or Esc) runs the top screen's back.
const stack = [];
let installed = false;

function install() {
  if (installed || typeof window === "undefined") return;
  installed = true;
  let sx = null;
  let sy = 0;
  window.addEventListener("touchstart", (e) => {
    const t = e.touches[0];
    sx = e.touches.length === 1 && t.clientX <= 28 ? t.clientX : null;
    sy = t.clientY;
  }, { passive: true });
  window.addEventListener("touchend", (e) => {
    if (sx == null) return;
    const t = e.changedTouches[0];
    const dx = t.clientX - sx;
    const dy = Math.abs(t.clientY - sy);
    sx = null;
    if (dx > 70 && dy < dx * 0.6) stack[stack.length - 1]?.current?.();
  }, { passive: true });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && stack.length && !document.querySelector("[role=alertdialog],[data-state=open][role=dialog]:not([data-window-id])")) stack[stack.length - 1].current?.();
  });
}

export function useBackHandler(onBack, enabled = true) {
  const ref = useRef(onBack);
  ref.current = onBack;
  useEffect(() => {
    if (!enabled) return undefined;
    install();
    stack.push(ref);
    return () => { stack.splice(stack.indexOf(ref), 1); };
  }, [enabled]);
}
