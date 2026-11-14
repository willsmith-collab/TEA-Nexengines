import { SignWall } from "@/components/docs/SignWall";
import React, { useEffect, useState } from "react";
import { TeaWordmark } from "@/components/TeaWordmark";
import { useNavigate } from "react-router-dom";
import { Loader2, LogOut } from "lucide-react";
import { PARTNER_TOKEN_KEY, parPref, portalApi, typeLabel } from "@/lib/partnerApi";
import { ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import PortalResidents from "@/components/partner/PortalResidents";
import { PortalAgency, PortalReferrals, PortalSponsorships } from "@/components/partner/PortalSections";
import { TeaLogo } from "@/components/TeaLogo";
import ProgramStatsView from "@/components/nds/windows/partner/ProgramStatsView";
import { partnerDocsApi } from "@/lib/docsApi";
import { SignList } from "@/components/docs/SignList";

import PartnerSchedule, { PartnerUpcoming } from "@/components/nds/windows/sch/PartnerSchedule";
import PartnerTasks from "@/components/nds/windows/sch/PartnerTasks";

const PortalDocuments = () => <div className="p-1"><SignList api={partnerDocsApi} base="/partner" prefix="portal-docs" /></div>;

function PortalStats() {
  const [state, load] = useLoad(() => portalApi.get("/portal/stats"), []);
  if (state.loading && !state.data) return <Loading testid="portal-stats-loading" />;
  if (state.error) return <ErrorBox testid="portal-stats-error" error={state.error} onRetry={load} />;
  return <ProgramStatsView s={state.data} testid="portal-stats" />;
}

const SECTIONS = [["residents", "Residents", "view_resident_profile", PortalResidents], ["agency", "Agency distributions", "view_agency_distributions", PortalAgency],
  ["referrals", "Referrals", "submit_referrals", PortalReferrals], ["sponsorships", "Sponsorships", "manage_sponsorships", PortalSponsorships],
  ["stats", "Program stats", "view_program_stats", PortalStats], ["schedule", "Schedule", "view_schedule", PartnerSchedule], ["documents", "Documents", "view_documents", PortalDocuments]];

export default function PartnerPortalPage() {
  const nav = useNavigate();
  const [me, setMe] = useState(null);
  const [section, setSectionState] = useState(() => parPref.get("portal_section", ""));
  const setSection = (v) => { parPref.set("portal_section", v); setSectionState(v); };
  useEffect(() => {
    if (!localStorage.getItem(PARTNER_TOKEN_KEY)) { nav("/partner/login"); return; }
    portalApi.get("/portal/me").then(setMe).catch(() => { localStorage.removeItem(PARTNER_TOKEN_KEY); nav("/partner/login"); });
  }, [nav]);
  if (!me) return <div className="min-h-screen bg-[#07080a] flex items-center justify-center"><Loader2 className="h-5 w-5 animate-spin text-[#d4a017]" /></div>;
  const allowed = SECTIONS.filter(([, , p]) => !p || me.permissions[p]?.granted);
  const active = allowed.find(([k]) => k === section) || allowed[0];
  const logout = () => { localStorage.removeItem(PARTNER_TOKEN_KEY); nav("/partner/login"); };
  return (
    <div data-testid="partner-portal" className="min-h-screen bg-[#07080a] text-white">
      <SignWall api={partnerDocsApi} base="/partner" onSignOut={logout} />
      <header className="border-b border-white/10 px-5 sm:px-10 py-5 flex flex-wrap items-center gap-4">
        <TeaLogo size={44} testid="portal-brand-logo" />
        <div><div className="font-mono text-[10px] tracking-[0.3em] uppercase text-[#d4a017]"><TeaWordmark small text="The Exchange Alliance" testid="portal-wordmark" /> · Partner Portal</div>
          <h1 data-testid="portal-partner-name" className="text-xl font-semibold">{me.partner.first_name} {me.partner.last_name} <span className="text-white/40 text-sm font-normal">· {typeLabel(me.partner.type)}{me.partner.organization ? ` · ${me.partner.organization}` : ""}</span></h1></div>
        <button type="button" onClick={logout} data-testid="portal-logout" className="ml-auto inline-flex items-center gap-1.5 text-sm text-white/60 hover:text-white"><LogOut className="h-4 w-4" /> Sign out</button>
      </header>
      <div className="px-5 sm:px-10 py-8 grid md:grid-cols-[200px_1fr] gap-8">
        <nav className="flex md:flex-col gap-1 overflow-x-auto">
          {allowed.map(([k, l]) => (
            <button key={k} type="button" onClick={() => setSection(k)} data-testid={`portal-nav-${k}`} aria-pressed={active?.[0] === k}
              className={`text-left whitespace-nowrap px-3 py-2 rounded-md text-sm transition-colors ${active?.[0] === k ? "bg-[#d4a017]/10 text-[#d4a017]" : "text-white/60 hover:text-white hover:bg-white/[0.03]"}`}>{l}</button>
          ))}
        </nav>
        <main data-testid={`portal-section-${active?.[0] || "none"}`} className="space-y-5">
          {me.permissions.view_schedule?.granted && active?.[0] !== "schedule" && <PartnerUpcoming onOpen={() => setSection("schedule")} />}
          {me.permissions.view_tasks?.granted && <PartnerTasks />}
          {active ? React.createElement(active[3], { perms: me.permissions }) : <p data-testid="portal-no-access" className="text-white/60">Your account doesn't have any views enabled yet. Your Exchange Alliance contact can update your access.</p>}
        </main>
      </div>
    </div>
  );
}
