import React, { useState } from "react";
import { Search, User2 } from "lucide-react";
import { KIND_LABEL, peopleApi } from "@/lib/peopleApi";
import { Empty, ErrorBox, Loading, useLoad } from "@/components/nds/windows/finance/parts";
import { Pill } from "@/components/nds/windows/resident/ui";
import PersonDetail from "./PersonDetail";
import { KeepOne } from "./KeepOne";
import { AddPersonButton, RowActions } from "./PeopleActions";

const KINDS = [["", "Everyone"], ["staff", "Staff"], ["partner", "Partners"], ["contract_vendor", "Vendors"]];
const chip = (on) => `px-3 py-1.5 rounded-sm border font-mono text-[10px] tracking-[0.18em] uppercase ${on ? "border-nex-gold text-nex-gold bg-nex-gold/10" : "border-white/10 text-nex-muted hover:text-nex-silver"}`;

/** People card: roster of staff, partners and vendors; tap one for their profile card. */
export default function PeopleContent({ win }) {
  const focus = win?.payload?.focus;
  const [sel, setSel] = useState(focus?.kind ? { kind: focus.kind, id: focus.id } : null);
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("active");
  const [q, setQ] = useState("");
  const [clash, setClash] = useState(null);
  const [state, load] = useLoad(() => peopleApi.get("", { kind, status }), [kind, status]);
  if (sel) return <PersonDetail kind={sel.kind} pid={sel.id} onBack={() => { setSel(null); load(); }} />;
  const s = q.trim().toLowerCase();
  const rows = (state.data?.people || []).filter((p) => !s || `${p.name} ${p.email || ""} ${p.subtitle}`.toLowerCase().includes(s));
  return (
    <div className="p-5 space-y-4" data-testid="people-roster">
      <div className="flex flex-wrap gap-2">
        {KINDS.map(([k, v]) => <button key={k || "all"} type="button" onClick={() => setKind(k)} data-testid={`people-kind-${k || "all"}`} className={chip(kind === k)}>{v}</button>)}
        <span className="mx-1 w-px bg-white/10" />
        {[["active", "Active"], ["archived", "Archived"]].map(([k, v]) => <button key={k} type="button" onClick={() => setStatus(k)} data-testid={`people-status-${k}`} className={chip(status === k)}>{v}</button>)}
        <AddPersonButton kind={kind} onDone={load} />
      </div>
      <div className="relative">
        <Search className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-nex-muted" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, email or organization" data-testid="people-search"
          className="w-full pl-9 pr-3 py-2 bg-black/40 border border-white/10 focus:border-nex-gold/60 outline-none text-nex-silver font-mono text-sm rounded-sm" />
      </div>
      {state.loading && !state.data ? <Loading testid="people-loading" /> : state.error ? <ErrorBox testid="people-error" error={state.error} onRetry={load} />
        : !rows.length ? <Empty testid="people-empty">No one matches.</Empty> : (
          <ul className="divide-y divide-white/5 border border-white/10 rounded-sm" data-testid="people-list">
            {rows.map((p) => (
              <li key={`${p.kind}-${p.id}`} className="flex items-center">
                <button type="button" onClick={() => setSel({ kind: p.kind, id: p.id })} data-testid={`people-row-${p.id}`} className="flex-1 min-w-0 text-left px-4 py-3 flex items-center gap-3 hover:bg-white/[0.03] transition-colors">
                  <span className="h-9 w-9 shrink-0 rounded-full grid place-items-center bg-nex-gold/15 text-nex-gold border border-nex-gold/40"><User2 className="h-4 w-4" /></span>
                  <span className="flex-1 min-w-[120px]">
                    <span className="block text-nex-silver truncate">{p.name}</span>
                    <span className="block text-xs text-nex-muted truncate">{p.subtitle}{p.email ? ` · ${p.email}` : ""}</span>
                  </span>
                  <span className="hidden sm:contents"><Pill tone="blue">{KIND_LABEL[p.kind]}</Pill>
                  {p.waiting > 0 && <Pill tone="yellow">{p.waiting} to sign</Pill>}
                  <Pill tone="dim">{p.signed} signed</Pill></span>
                </button>
                {(p.linked || []).map((l) => (
                  <button key={l.id} type="button" onClick={() => setSel({ kind: l.kind, id: l.id })} data-testid={`people-linked-${p.id}-${l.id}`} title="Open their PMC partner record"
                    className="hidden sm:inline-block mr-2 px-2 py-1 rounded-full border border-nex-gold/40 text-nex-gold font-mono text-[9px] tracking-[0.14em] uppercase hover:bg-nex-gold/10 transition-colors whitespace-nowrap">{l.label}</button>))}
                {p.also_in?.length > 0 && (
                  <button type="button" onClick={() => setClash(p)} data-testid={`people-clash-${p.id}`} title="This person is in more than one group"
                    className="mr-3 px-2 py-1 rounded-full border border-red-400/60 text-red-300 bg-red-500/10 font-mono text-[9px] tracking-[0.14em] uppercase hover:bg-red-500/20 transition-colors whitespace-nowrap">
                    Also {p.also_in.map((o) => KIND_LABEL[o.kind]).join(" + ")} · pick one</button>)}
                <RowActions p={p} onDone={load} />
              </li>))}
          </ul>)}
      {clash && <KeepOne person={clash} onClose={() => setClash(null)} onDone={() => { setClash(null); load(); }} />}
    </div>
  );
}
