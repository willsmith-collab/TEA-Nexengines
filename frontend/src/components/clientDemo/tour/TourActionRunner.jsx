import { useEffect, useRef } from "react";
import { useGuidedTour } from "@/lib/guidedTour";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const q = (tid) => document.querySelector(`[data-testid="${tid}"]`);
const click = (tid) => { const el = q(tid); if (el && !el.disabled) el.click(); return !!el; };

const waitFor = async (tid, timeout = 4000) => {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    if (q(tid)) return true;
    await wait(120);
  }
  return false;
};

// Scripted "live" interactions the guided tour performs on Phase 1.
const ACTIONS = {
  "open-phase1": async () => {
    const t = q("nds-accordion-toggle-phase1_veroogle");
    if (t && t.getAttribute("aria-expanded") === "false") t.click();
  },
  "open-phase2": async () => {
    const t = q("nds-accordion-toggle-phase2_veroogle");
    if (t && t.getAttribute("aria-expanded") === "false") t.click();
  },
  "open-phase3": async () => {
    const t = q("nds-accordion-toggle-phase3_veroogle");
    if (t && t.getAttribute("aria-expanded") === "false") t.click();
  },
  "run-t3100": async () => { await wait(2000); click("veroogle-t3100-run"); },
  "run-t3200": async () => { await wait(1800); click("veroogle-t3200-run"); },
  "run-t3300": async () => { await wait(1800); click("veroogle-t3300-run"); },
  "run-t4100": async () => { await wait(1800); click("veroogle-t4100-run"); },
  "run-t2500": async () => { await wait(2200); click("veroogle-t2500-run"); },
  "run-t2220": async () => { await wait(1800); click("veroogle-t2220-run"); },
  "run-t2300": async () => { await wait(1800); click("veroogle-t2300-run"); },
  "run-t2400": async () => { await wait(1500); click("veroogle-t2400-run"); },
  scrape: async () => {
    await wait(900);
    click("veroogle-t1010-scrape");
    if (!(await waitFor("veroogle-t1010-push-0", 5000))) return;
    for (let i = 0; i < 5; i += 1) { await wait(450); click(`veroogle-t1010-push-${i}`); }
  },
  score: async () => {
    await wait(1500);
    for (let i = 0; i < 3; i += 1) { await wait(700); click(`veroogle-t1020-push-${i}`); }
  },
  pipeline: async () => {
    await wait(1800);
    const first = document.querySelector('[data-testid^="veroogle-t1030-advance-"]');
    if (!first) return;
    const tid = first.getAttribute("data-testid");
    for (let i = 0; i < 2; i += 1) { click(tid); await wait(1300); }
    click("veroogle-t1030-seq-email");
    await wait(900);
    click("veroogle-t1030-send-touch");
  },
  statement: async () => {
    await wait(1500);
    click("veroogle-t1040-sample");
  },
};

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
    wasActive.current = isActive;
  }, [isActive, onReset]);

  useEffect(() => {
    const action = isActive && current?.action;
    if (!action || ran.current.has(current.id) || !ACTIONS[action]) return;
    ran.current.add(current.id);
    ACTIONS[action]();
  }, [isActive, current]);

  return null;
}
