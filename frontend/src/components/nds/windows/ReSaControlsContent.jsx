import React, { useEffect, useState } from "react";
import { reApi, errMsg, fmtDateTime, pretty, rePref, INTAKE_LABEL, INTAKE_TONE } from "@/lib/residentApi";
import { useIsSuper } from "@/components/nds/windows/finance/InvoiceActions";
import { Pill, Empty, ErrorLine } from "@/components/nds/windows/resident/ui";
import { AuditRow, ResidentControls, StaffAccess, STATUS_TONE } from "@/components/nds/windows/resident/SaParts";
import { HowToFix } from "@/components/nds/HowToFix";
import { RolesBoard } from "@/components/nds/windows/resident/RolesBoard";
import { ArchiveViewChips, countViews, inView, normView } from "@/components/nds/ArchiveView";
import { OpenResidentButton } from "@/components/nds/OpenResidentButton";
import { CardDeck, CardsBack, useCardTabs } from "@/components/nds/TabCards";
import { Contact } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { ResidentContactList } from "@/components/nds/windows/resident/contacts/ResidentContactList";
import { AccessMatrix } from "@/components/nds/windows/resident/access/AccessMatrix";
import { MyAccess } from "@/components/nds/windows/resident/access/MigrationReport";
import { Grid3x3, CopyX, Clapperboard } from "lucide-react";
import ShowcaseLauncher from "@/components/nds/windows/showcase/ShowcaseLauncher";
import { DuplicateRecords } from "@/components/nds/windows/resident/dupes/DuplicateRecords";

const TABS = [["residents", "Residents"], ["agreement", "Agreement audit"], ["intake", "Intake audit"], ["staff", "Staff access"], ["roles", "Roles"], ["contacts", "Resident Contact List"], ["access", "Access matrix"], ["dupes", "Duplicate Records"], ["showcase", "Platform Showcase"]];

export default function ReSaControlsContent() {
  const isSuper = useIsSuper();
  const { user } = useAuth();
  const perms = user?.role === "partner_user" ? [] : user?.staff_permissions || [];
  const canExport = isSuper || perms.includes("export_resident_contacts");
  const canDupes = isSuper || perms.includes("hard_delete_duplicates");
  const [limitedTab, setLimitedTab] = useState(null);
  const ct = useCardTabs(rePref.get("sa_tab", "residents"), (v) => rePref.set("sa_tab", v));
  const tab = ct.tab;
  const [intake, setIntake] = useState(() => rePref.get("sa_intake", "all"));
  const [data, setData] = useState(null);
  const [staff, setStaff] = useState([]);
  const [open, setOpen] = useState(null);
  const [error, setError] = useState(null);
  const [view, setViewRaw] = useState(() => normView(rePref.get("sa_view", "active")));
  const setView = (v) => { rePref.set("sa_view", v); setViewRaw(v); };
  const load = () => reApi.get("/sa/residents").then(setData).catch((e) => setError(errMsg(e)));
  useEffect(() => { if (isSuper) load(); }, [isSuper]);
  useEffect(() => { if (isSuper && tab === "residents") reApi.get("/sa/staff").then((d) => setStaff(d.staff)).catch(() => {}); }, [isSuper, tab]);
  if (!isSuper && (canExport || canDupes)) {
    const lt = limitedTab || (canExport ? "contacts" : "dupes");
    return (
      <div data-testid="sa-controls-content" className="h-full overflow-y-auto p-5 space-y-3">
        {canExport && canDupes && <div className="flex gap-1">{[["contacts", "Resident Contact List"], ["dupes", "Duplicate Records"]].map(([k, l]) => <button key={k} type="button" onClick={() => setLimitedTab(k)} data-testid={`sa-limited-tab-${k}`} className={`px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.16em] border-b-2 ${lt === k ? "border-nex-gold text-nex-gold" : "border-transparent text-nex-muted"}`}>{l}</button>)}</div>}
        {lt === "contacts" ? <ResidentContactList /> : <DuplicateRecords />}
      </div>
    );
  }
  if (!isSuper) return <div className="p-5"><Empty testId="sa-forbidden">SA Controls are for Super Admins only.</Empty><MyAccess /></div>;
  const setTab = ct.open;
  const setI = (v) => { rePref.set("sa_intake", v); setIntake(v); };
  const all = data?.residents || [];
  const rows = all.filter((r) => inView(r, view));
  const unsigned = rows.filter((r) => !r.agreement_signed).length;
  const notDone = rows.filter((r) => r.intake_status !== "complete").length;
  const cards = [
    { id: "residents", tone: "people", desc: "Status, phase, case manager and resident controls", stat: data ? rows.length : null, note: "residents" },
    { id: "agreement", tone: "comms", desc: "Who has and hasn't signed the program agreement", stat: data ? unsigned : null, note: "unsigned", alert: unsigned > 0 },
    { id: "intake", tone: "data", desc: "Intake progress across residents", stat: data ? notDone : null, note: "intake not complete", alert: notDone > 0 },
    { id: "staff", tone: "system", desc: "Staff roles and what they can open" },
    { id: "roles", tone: "system", desc: "Create roles like Leadership, pick what they can do and see, assign people" },
    { id: "dupes", tone: "data", icon: CopyX, desc: "Possible duplicate residents, files, notes, check-ins, staff and partners — compare and hard delete" },
    { id: "access", tone: "system", icon: Grid3x3, desc: "Per-person See / Edit for every card, staff and partners" },
    { id: "contacts", tone: "people", icon: Contact, desc: "Pick residents and download name, date of birth, phone, property and status as CSV or PDF" },
    { id: "showcase", tone: "content", icon: Clapperboard, desc: "Cinematic, narrated presentation of every engine and a resident impact story — for investor and leadership meetings" },
  ].map((c) => ({ ...c, label: TABS.find(([k]) => k === c.id)[1] }));
  return (
    <div data-testid="sa-controls-content" className="flex flex-col h-full">
      {!ct.compact && <div role="tablist" className="px-5 pt-3 flex flex-wrap gap-1 border-b border-white/10">
        {TABS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)} data-testid={`sa-tab-${k}`} className={`px-3 py-2 font-mono text-[10px] tracking-[0.18em] uppercase border-b-2 whitespace-nowrap transition-colors ${tab === k ? "border-nex-gold text-nex-gold" : "border-transparent text-nex-muted hover:text-nex-silver"}`}>{l}</button>)}
      </div>}
      <div ref={ct.ref} className="flex-1 overflow-y-auto p-5 space-y-3">
        <ErrorLine testId="sa-error">{error}</ErrorLine>
        {ct.deck && <CardDeck testid="sa-cards" items={cards} onOpen={setTab} />}
        {ct.compact && !ct.deck && <CardsBack testid="sa-cards-back" className="" label={TABS.find(([k]) => k === tab)[1]} onClick={ct.close} />}
        {!ct.deck && <>
        {!["staff", "roles", "contacts", "access", "dupes", "showcase"].includes(tab) && <ArchiveViewChips prefix="sa-residents" view={view} setView={setView} counts={countViews(all)} size="sm" />}
        {tab === "residents" && (
          <ul data-testid="sa-residents" className="divide-y divide-white/5 border border-white/5 rounded-sm">
            {rows.map((r) => (
              <li key={r.id}>
                <button type="button" onClick={() => setOpen(open === r.id ? null : r.id)} data-testid={`sa-res-${r.id}`} className="w-full px-3 py-2 flex items-center gap-3 text-left text-sm hover:bg-nex-gold/5 transition-colors">
                  <span className="flex-1 text-nex-silver">{r.first_name} {r.last_name}</span>
                  <OpenResidentButton residentId={r.id} name={`${r.first_name} ${r.last_name}`} />
                  <Pill tone={STATUS_TONE[r.status] || "dim"} data-testid={`sa-res-status-${r.id}`}>{pretty(r.status)}</Pill>
                  <Pill tone="dim" data-testid={`sa-res-phase-${r.id}`}>Phase {r.current_phase}</Pill>
                  <span className="text-[11px] text-nex-muted hidden sm:inline">{r.case_manager?.name || "no case manager"}</span>
                </button>
                {open === r.id && <ResidentControls r={r} meta={data} staff={staff} onChanged={load} />}
              </li>
            ))}
          </ul>
        )}
        {tab === "agreement" && (<>
          <div data-testid="sa-agreement-unsigned" className="text-sm text-red-300">{rows.filter((r) => !r.agreement_signed).length} resident(s) have not signed the program agreement</div>
          <ul className="divide-y divide-white/5 border border-white/5 rounded-sm">{[...rows].sort((a, b) => a.agreement_signed - b.agreement_signed).map((r) => (
            <AuditRow key={r.id} r={r}>{r.agreement_signed ? <span className="text-xs text-emerald-300">Signed {fmtDateTime(r.program_agreement_signed_at)}</span> : <span className="inline-flex flex-col items-end gap-1"><Pill tone="red" data-testid={`sa-unsigned-${r.id}`}>Unsigned</Pill><HowToFix code="agreement_unsigned" testid={`fix-agreement-${r.id}`} details={`${r.first_name} ${r.last_name}`} /></span>}</AuditRow>))}</ul>
        </>)}
        {tab === "intake" && (<>
          <div className="flex gap-1.5">{["all", "not_started", "in_progress", "complete"].map((k) => <button key={k} type="button" onClick={() => setI(k)} data-testid={`sa-intake-filter-${k}`} aria-pressed={intake === k} className={`px-2.5 py-1 rounded-full border font-mono text-[9px] uppercase ${intake === k ? "border-nex-gold text-nex-gold" : "border-white/10 text-nex-muted"}`}>{k === "all" ? "All" : INTAKE_LABEL[k]}</button>)}</div>
          <ul className="divide-y divide-white/5 border border-white/5 rounded-sm">{rows.filter((r) => intake === "all" || r.intake_status === intake).map((r) => (
            <AuditRow key={r.id} r={r}><Pill tone={INTAKE_TONE[r.intake_status]} data-testid={`sa-intake-${r.id}`}>{INTAKE_LABEL[r.intake_status]}</Pill></AuditRow>))}</ul>
        </>)}
        {tab === "staff" && <StaffAccess />}
        {tab === "roles" && <RolesBoard />}
        {tab === "contacts" && <ResidentContactList />}
        {tab === "access" && <AccessMatrix />}
        {tab === "dupes" && <DuplicateRecords />}
        {tab === "showcase" && <ShowcaseLauncher />}
        </>}
      </div>
    </div>
  );
}
