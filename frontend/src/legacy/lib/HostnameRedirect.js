/**
 * 🌐 HostnameRedirect — hostname-based path rewriting for vanity domains.
 *
 * Production has TWO domains pointed at the same deployment:
 *   1. The Exchange Alliance canonical host (e.g. hoh2life.com)
 *   2. learninginstituteforempowerment.com (vanity domain for L.I.F.E., LLC)
 *
 * When a visitor lands on the L.I.F.E. vanity domain we don't want them to
 * see the TEA landing page — we want them to see the L.I.F.E. marketing
 * site. This component rewrites the path on the fly:
 *
 *   learninginstituteforempowerment.com/              → /life-empowerment
 *   learninginstituteforempowerment.com/contact       → /life-empowerment/contact
 *   learninginstituteforempowerment.com/about         → /life-empowerment/about
 *   learninginstituteforempowerment.com/life-empowerment/*  → unchanged (no double-prefix)
 *   learninginstituteforempowerment.com/admin/*       → unchanged (SA portal stays accessible)
 *   learninginstituteforempowerment.com/api/*         → unchanged (API stays accessible)
 *
 * `HostnameAwareLanding` is exported separately and used by the root route
 * to handle the special case where a visitor hits literally `/` on the
 * vanity domain — that one is rendered directly as the LIFE marketing
 * home (no flash of TEA, no extra redirect hop).
 */
import { useEffect } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import Landing from "../pages/Landing"; // ← TEA canonical landing

// Hosts that should be auto-rewritten into /life-empowerment/* paths.
// Both with and without the www prefix; the redirect logic strips www
// implicitly via endsWith but listing them explicitly makes the intent
// unambiguous to any future maintainer.
const LIFE_VANITY_HOSTS = [
  "learninginstituteforempowerment.com",
  "www.learninginstituteforempowerment.com",
];

// Path prefixes that MUST NOT be rewritten — these surfaces stay
// reachable on every hostname (admin portal, API, the LIFE marketing
// routes themselves, etc.).
// 🩹 2026-06-14 — `/life.llc` removed with the Sovereign Workspace nuke.
const PASSTHROUGH_PREFIXES = [
  "/life-empowerment",
  "/admin",
  "/api",
  "/sitemap.xml",
  "/robots.txt",
];

function _isLifeVanity() {
  if (typeof window === "undefined") return false;
  return LIFE_VANITY_HOSTS.includes(window.location.hostname.toLowerCase());
}

function _shouldRewrite(pathname) {
  if (pathname === "/" || pathname === "") return true;
  return !PASSTHROUGH_PREFIXES.some((p) => pathname === p || pathname.startsWith(p + "/"));
}

/**
 * Mounted ONCE at the top of the route tree. Watches for in-app
 * navigation events that — combined with the vanity hostname — should
 * rewrite the visitor onto the /life-empowerment/* tree.
 *
 * The initial paint at `/` is handled by `<HostnameAwareLanding/>`
 * (mounted as the root Route element) so visitors never see a flash
 * of the TEA landing page on the vanity domain.
 */
export function HostnameRedirect() {
  const loc = useLocation();
  const nav = useNavigate();

  useEffect(() => {
    if (!_isLifeVanity()) return;
    if (!_shouldRewrite(loc.pathname)) return;
    // Map `/contact` → `/life-empowerment/contact`, `/about` → `/life-empowerment/about`, etc.
    const target = "/life-empowerment" + (loc.pathname === "/" ? "" : loc.pathname) + loc.search + loc.hash;
    nav(target, { replace: true });
  }, [loc.pathname, loc.search, loc.hash, nav]);

  return null;
}

/**
 * Wraps the root `/` route. On the vanity hostname, returns a
 * `<Navigate>` to `/life-empowerment` instead of rendering the TEA
 * landing page — so the first paint goes straight to the right place
 * with no flash and no second network round-trip.
 */
export function HostnameAwareLanding() {
  if (_isLifeVanity()) {
    return <Navigate to="/life-empowerment" replace />;
  }
  return <Landing />;
}
