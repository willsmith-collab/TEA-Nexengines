# Universal Engine Card Standard (set 2026-10-13, reference: Campus Resident + Pillar Engine)
Every engine card on the OS board MUST follow this pattern — no inline board sections, no direct openWindow calls from layouts.
1. Register a capability tuple in backend nex_os.py `_capabilities_template()`:
   (id, label, tag, status, icon, description, modal_kind, href, tier, credits). Use the NEXT FREE cap id (check existing ids — cap_25 = Credit Billing, cap_26 = Pillar Engine). Optional live tile metric in `/nex-os/capability-metrics`.
2. Register the window kind (same string as modal_kind) in:
   - frontend/src/lib/floatingWindows.jsx DEFAULT_SIZE
   - frontend/src/components/nds/windows/WindowLayer.jsx KIND_MAP { Content, kicker } + import
3. Content component: components/nds/windows/<Name>Content.jsx — default export, self-fetching, loading/empty/error states, data-testid on everything. Drill-down = in-place via local `selected` state (no second window).
4. Detail component in components/nds/windows/<domain>/ with a static TABS array; active tab gets the entity + onChanged.
5. Thin axios client src/lib/<domain>Api.js (Bearer from localStorage nex_token). localStorage keys namespaced tea_<domain>_*.
6. Do not copy domain-specific logic (e.g. resident PHI encryption) into other engines.
