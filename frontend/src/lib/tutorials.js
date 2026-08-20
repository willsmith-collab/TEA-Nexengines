/**
 * NEX Tutorial Manifest
 * ---------------------
 * Videos are managed at /admin/tutorials via the object-storage-backed
 * uploader. This module fetches the live manifest from the backend on
 * demand, caches it in memory, and exposes seen/opt-out helpers.
 */
import axios from "axios";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const OPT_OUT_KEY = "nex_tutorial_optout";
const SEEN_KEY_FN = (k) => `nex_tutorial_seen__${k}`;

// Titles per capability so an unpopulated slot still renders sensibly.
// Keys follow the `<industry>.<slot>` pattern — 33 total (3 verticals ×
// (1 overview + 10 steps)). The admin uploader lists all 33 explicitly.
const DEFAULT_TITLES = {
  "field_services.overview":   "Field Services · Welcome Tour",
  "legal_finance.overview":    "Legal & Finance · Welcome Tour",
  "health_wellness.overview":  "Health & Wellness · Welcome Tour",
};

let _manifest = null;
let _inflight = null;

async function loadManifest() {
  if (_manifest) return _manifest;
  if (_inflight) return _inflight;
  _inflight = axios.get(`${API}/tutorials`)
    .then(r => { _manifest = r.data.items || {}; return _manifest; })
    .catch(() => { _manifest = {}; return _manifest; })
    .finally(() => { _inflight = null; });
  return _inflight;
}

/** Async: returns the live entry ({url,title,size,...}) for a key, or null. */
export async function fetchTutorial(key) {
  const m = await loadManifest();
  return m[key] || null;
}

/** Async: is the tutorial ready to render for this user? */
export async function isTutorialAvailable(key) {
  if (localStorage.getItem(OPT_OUT_KEY) === "1") return false;
  if (localStorage.getItem(SEEN_KEY_FN(key)) === "1") return false;
  const entry = await fetchTutorial(key);
  return !!(entry && entry.url);
}

export function getTitle(key) { return DEFAULT_TITLES[key] || key; }
export function markTutorialSeen(key) { localStorage.setItem(SEEN_KEY_FN(key), "1"); }
export function optOutAllTutorials()  { localStorage.setItem(OPT_OUT_KEY, "1"); }
export function resetAllTutorials() {
  localStorage.removeItem(OPT_OUT_KEY);
  // Sweep every possible seen flag across all 33 slots.
  const industries = ["field_services", "legal_finance", "health_wellness"];
  const slots = ["overview", "step_1", "step_2", "step_3", "step_4", "step_5",
                 "step_6", "step_7", "step_8", "step_9", "step_10"];
  industries.forEach(i => slots.forEach(s => localStorage.removeItem(SEEN_KEY_FN(`${i}.${s}`))));
  _manifest = null;
}
