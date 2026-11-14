import React, { useEffect, useState } from "react";
import { Archive, ArrowLeft, FileText, Loader2, NotebookPen, User2, Users } from "lucide-react";
import { KIND_LABEL, peopleApi, peopleErr } from "@/lib/peopleApi";
import { Pill } from "@/components/nds/windows/resident/ui";
import { CardTile } from "@/components/nds/windows/resident/ResidentCards";
import PersonProfile from "./PersonProfile";
import PersonDocs from "./PersonDocs";
import PersonNotes from "./PersonNotes";
import PersonResidents from "./PersonResidents";
import PersonArchive from "./PersonArchive";

const TABS = [
  ["profile", "Profile", PersonProfile, User2, "people", "Contact details, role and their signing profile"],
  ["documents", "Documents", PersonDocs, FileText, "content", "Signed copies, what's still waiting, and sending a document"],
  ["notes", "Notes", PersonNotes, NotebookPen, "comms", "Notes written by staff"],
  ["residents", "Linked residents", PersonResidents, Users, "ops", "Residents they work with"],
  ["archive", "Archive", PersonArchive, Archive, "system", "Archive or restore their access"],
];

/** Profile card for a staff member, partner or contract vendor: same layout as the resident file. */
export default function PersonDetail({ kind, pid, onBack }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [tab, setTab] = useState(null);
  const load = () => peopleApi.get(`/${kind}/${pid}`).then(setD).catch((e) => setErr(peopleErr(e)));
  useEffect(() => { load(); }, [kind, pid]); // eslint-disable-line react-hooks/exhaustive-deps
  const p = d?.person;
  const c = d?.counts || {};
  const stat = { profile: [d?.profile?.complete ? "Done" : "Not done", "signing profile", !d?.profile?.complete], documents: [c.signed, `signed · ${c.waiting} waiting`, c.waiting > 0],
    notes: [c.notes, "notes"], residents: [c.residents, "linked"], archive: [p?.archived ? "Archived" : "Active", "status", p?.archived] };
  const active = TABS.find(([id]) => id === tab);
  const Active = active?.[2];
  return (
    <div data-testid="person-detail" className="flex flex-col h-full" style={{ minHeight: "520px" }}>
      <div className="px-5 pt-3 pb-3 border-b border-white/10">
        <button type="button" onClick={onBack} data-testid="person-detail-back" className="inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.22em] uppercase text-nex-gold hover:text-nex-goldbright">
          <ArrowLeft className="h-3.5 w-3.5" /> People list
        </button>
        {p && (
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <div className="h-11 w-11 rounded-full grid place-items-center bg-nex-gold/15 text-nex-gold border border-nex-gold/40"><User2 className="h-5 w-5" /></div>
            <div className="min-w-0 flex-1">
              <h3 data-testid="person-detail-name" className="text-lg font-semibold text-nex-silver truncate">{p.name}</h3>
              <div className="text-xs text-nex-muted truncate">{p.subtitle}{p.email ? ` · ${p.email}` : ""}{p.phone ? ` · ${p.phone}` : ""}</div>
              <div className="flex flex-wrap gap-2 mt-1">
                <Pill tone={p.archived ? "yellow" : "green"} data-testid="person-detail-status">{p.archived ? "archived" : p.status}</Pill>
                <Pill tone="blue" data-testid="person-detail-kind">{KIND_LABEL[kind]}</Pill>
                {c.waiting > 0 && <Pill tone="yellow" data-testid="person-detail-waiting">{c.waiting} to sign</Pill>}
              </div>
            </div>
          </div>)}
      </div>
      <div className="flex-1 overflow-y-auto p-5">
        {err ? <p className="text-red-300 text-sm" data-testid="person-detail-error">{err}</p>
          : !d ? <div className="flex items-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>
          : !Active ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3" data-testid="person-cards">
              {TABS.map(([id, label, , Icon, tone, desc]) => <CardTile key={id} testid={`person-card-${id}`} label={label} desc={desc} Icon={Icon} tone={tone}
                stat={String(stat[id][0] ?? "—")} note={stat[id][1]} alert={stat[id][2]} onOpen={() => setTab(id)} />)}
            </div>)
          : <>
            <button type="button" onClick={() => setTab(null)} data-testid="person-cards-back" className="mb-4 inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.2em] uppercase text-nex-gold hover:text-nex-goldbright transition-colors">
              <ArrowLeft className="h-3.5 w-3.5" /> All cards · <span className="text-nex-silver">{active[1]}</span>
            </button>
            <Active kind={kind} pid={pid} data={d} onChanged={load} />
          </>}
      </div>
    </div>
  );
}
