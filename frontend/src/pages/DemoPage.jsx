import React from "react";
import NexEnginesCoreLayout from "@/layouts/NexEnginesCoreLayout";

/**
 * /demo — Public NDS-1 prospect demo.
 *
 * Renders the exact same operator console layout as /os but in `demoMode`:
 *   • No auth guard (route is public in App.js).
 *   • Read endpoints (schema, kpis, live feed, capability metrics,
 *     step records) are already public — real live data is shown.
 *   • Write actions (Brief Intake, New Contact, SMS) are intercepted in
 *     `ActionContent` and `FrictionAudit` — they fake the round-trip and
 *     never touch the real CRM/briefs/SMS backends.
 *   • Right-click schema editor is disabled (`ndsEditor` swallows opens).
 *   • The System Console admin dropdown is replaced with a
 *     "Book Your Engine" CTA that deep-links to the Friction Audit.
 *
 * The old three-tab layout (Flow/Booking/Capital) lives in the sibling
 * demo components (LiveDemo, BookingDemo, CapitalDemo, DemoYouTubeHero)
 * and is intentionally preserved for reuse on future admin-embedded demos.
 */
export default function DemoPage() {
  return <NexEnginesCoreLayout demoMode />;
}
