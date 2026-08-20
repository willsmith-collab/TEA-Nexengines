/**
 * NEX Tutorial Manifest
 * ---------------------
 * Map any tutorial key → { videoUrl, title, duration, cta }
 * When a clip is available, drop the mp4 URL here and the popup activates
 * automatically. Empty entries silently no-op.
 *
 * Sandbox drawer keys used: intake, kanban, docs, inv, pay, analytics,
 * sched, wf, notify, crm. Non-sandbox pages can also register keys.
 */

// Any entry with videoUrl: "" is treated as "not ready yet" and skipped.
export const TUTORIALS = {
  // Sandbox capability tutorials (15s clips)
  "sandbox.intake":    { title: "Dynamic Intake · 15s Tour",   videoUrl: "", duration: 15 },
  "sandbox.kanban":    { title: "Job Board · 15s Tour",         videoUrl: "", duration: 15 },
  "sandbox.docs":      { title: "Document Vault · 15s Tour",    videoUrl: "", duration: 15 },
  "sandbox.inv":       { title: "Invoicing · 15s Tour",         videoUrl: "", duration: 15 },
  "sandbox.pay":       { title: "Payments · 15s Tour",          videoUrl: "", duration: 15 },
  "sandbox.analytics": { title: "Analytics · 15s Tour",         videoUrl: "", duration: 15 },
  "sandbox.sched":     { title: "Scheduling · 15s Tour",        videoUrl: "", duration: 15 },
  "sandbox.wf":        { title: "Workflow Logic · 15s Tour",    videoUrl: "", duration: 15 },
  "sandbox.notify":    { title: "Notifications · 15s Tour",     videoUrl: "", duration: 15 },
  "sandbox.crm":       { title: "CRM · 15s Tour",               videoUrl: "", duration: 15 },
  // Sandbox home overview
  "sandbox.overview":  { title: "NEX Sandbox · Quick Tour",     videoUrl: "", duration: 15 },
};

const OPT_OUT_KEY  = "nex_tutorial_optout";
const SEEN_KEY_FN  = (k) => `nex_tutorial_seen__${k}`;

// A tutorial is "available" when it has a videoUrl AND the user hasn't opted out
// AND they haven't seen this particular clip yet.
export function isTutorialAvailable(key) {
  const entry = TUTORIALS[key];
  if (!entry || !entry.videoUrl) return false;
  if (localStorage.getItem(OPT_OUT_KEY) === "1") return false;
  if (localStorage.getItem(SEEN_KEY_FN(key)) === "1") return false;
  return true;
}

export function markTutorialSeen(key)   { localStorage.setItem(SEEN_KEY_FN(key), "1"); }
export function optOutAllTutorials()    { localStorage.setItem(OPT_OUT_KEY, "1"); }
export function resetAllTutorials() {
  localStorage.removeItem(OPT_OUT_KEY);
  Object.keys(TUTORIALS).forEach(k => localStorage.removeItem(SEEN_KEY_FN(k)));
}
export function getTutorial(key) { return TUTORIALS[key]; }
