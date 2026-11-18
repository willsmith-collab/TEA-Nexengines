import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { apiClient } from "@/lib/auth";
import { errMsg, fmtDateTime, pretty } from "@/lib/residentApi";
import { ErrorLine, inputCls } from "@/components/nds/windows/resident/ui";
import { ActionList, EngineRow } from "./EngineRows";
import { MigrationReport } from "./MigrationReport";

const selCls = "px-2 py-1.5 bg-black/40 border border-white/10 text-nex-silver text-xs rounded-sm outline-none focus:border-nex-gold/60";
const btn = "px-3 py-1.5 border rounded-sm font-mono text-[10px] tracking-[0.16em] uppercase transition-colors disabled:opacity-40 disabled:cursor-not-allowed";

// Group lives outside People: defined inline it remounted on every parent render, so a real mouse click (mousedown → window focus re-render → mouseup) never fired.
function Group({ title, list, kind, sel, pick }) {
  return (
    <div><div className="font-mono text-[9px] tracking-[0.22em] uppercase text-nex-muted mb-1.5">{title}</div>
      <ul className="space-y-0.5">{list.map((p) => (
        <li key={p.id}><button type="button" onClick={() => pick(kind, p.id)} data-testid={`am-person-${kind}-${p.id}`}
          className={`w-full text-left px-2.5 py-1.5 rounded-sm text-sm transition-colors ${sel?.id === p.id ? "bg-nex-gold/10 text-nex-gold" : "text-nex-silver hover:bg-white/5"}`}>
          <div className="truncate">{p.name}</div>
          <div className="text-[10px] text-nex-muted">{kind === "staff" ? (p.is_super_admin ? "Super admin" : "Staff") : kind === "vendor" ? `${p.company || "Contract vendor"} · ${pretty(p.status)}` : kind === "leader" ? `Resident Leader · ${pretty(p.status)}` : `${pretty(p.type)} · ${pretty(p.status)}`}</div>
        </button></li>))}</ul></div>
  );
}

function People({ people, sel, pick }) {
  return <div data-testid="am-people" className="space-y-4"><Group title="Staff" list={people.staff} kind="staff" sel={sel} pick={pick} /><Group title="Partners" list={people.partners} kind="partner" sel={sel} pick={pick} /><Group title="Contract Vendors" list={people.vendors || []} kind="vendor" sel={sel} pick={pick} /><Group title="Resident Leaders" list={people.leaders || []} kind="leader" sel={sel} pick={pick} /></div>;
}

const roleMap = (r) => r.card_access || Object.fromEntries((r.cards || []).map((c) => [c, "view"]));

export function AccessMatrix({ fixed = null }) {
  const [cat, setCat] = useState(null);
  const [people, setPeople] = useState(null);
  const [sel, setSel] = useState(null);
  const [person, setPerson] = useState(null);
  const [draft, setDraft] = useState({});
  const [acts, setActs] = useState(new Set());
  const [copy, setCopy] = useState("");
  const [roleTitle, setRoleTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const loadPeople = () => apiClient.get("/access/people").then((r) => setPeople(r.data));
  useEffect(() => { Promise.all([apiClient.get("/access/catalog").then((r) => setCat(r.data)), loadPeople()]).catch((e) => setError(errMsg(e))); }, []);
  const pick = (kind, id) => {
    setSel({ kind, id }); setPerson(null); setError(null); setCopy("");
    apiClient.get(`/access/person/${kind}/${id}`).then((r) => { setPerson(r.data); setDraft(r.data.card_access || {}); setActs(new Set(r.data.actions || [])); }).catch((e) => setError(errMsg(e)));
  };
  useEffect(() => { if (fixed && people) pick(fixed.kind, fixed.id); }, [fixed?.kind, fixed?.id, !!people]); // eslint-disable-line react-hooks/exhaustive-deps
  const engines = useMemo(() => (cat?.engines || []).map((e) => ({ ...e, cards: e.cards.filter((c) => !(c.sa_only && sel?.kind !== "staff")) })).filter((e) => e.cards.length), [cat, sel]);
  const valid = useMemo(() => new Set(engines.flatMap((e) => e.cards.map((c) => c.id))), [engines]);
  const set = (id, lv) => setDraft((d) => { const n = { ...d }; if (lv) n[id] = lv; else delete n[id]; return n; });
  const setMany = (ids, lv, isSee) => setDraft((d) => { const n = { ...d }; ids.forEach((id) => { if (!lv) delete n[id]; else if (isSee) n[id] = n[id] || "view"; else n[id] = lv; }); return n; });
  const allActs = sel?.kind === "partner" ? cat?.actions?.partner || [] : sel?.kind === "vendor" ? [] : cat?.actions?.staff || [];
  const actionsFor = (cid) => allActs.filter((a) => a.card === cid);
  const loose = allActs.filter((a) => !valid.has(a.card));
  const toggle = (k) => setActs((x) => { const n = new Set(x); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const actsDirty = person && person.actions && [...acts].sort().join() !== [...person.actions].sort().join();
  const dirty = person && (actsDirty || JSON.stringify(Object.entries(draft).sort()) !== JSON.stringify(Object.entries(person.card_access || {}).sort()));
  const locked = !person || person.is_super_admin;
  const doCopy = async (v) => {
    setCopy(v); if (!v) return;
    const [kind, id] = v.split(":");
    try {
      const role = kind === "role" && people.roles.find((r) => r.id === id);
      const full = role ? null : (await apiClient.get(`/access/person/${kind}/${id}`)).data;
      const src = role ? roleMap(role) : full.card_access;
      if (role?.permissions) setActs(new Set(role.permissions));
      else if (full?.actions && kind === sel.kind) setActs(new Set(full.actions));
      if (!src) { toast.error("That person is a super admin with full access — pick someone else"); return; }
      setDraft(Object.fromEntries(Object.entries(src).filter(([c]) => valid.has(c))));
      toast.success("Copied. Review, then Save.");
    } catch (e) { setError(errMsg(e)); }
  };
  const save = async () => {
    setBusy(true); setError(null);
    try {
      const { data } = await apiClient.put(`/access/person/${sel.kind}/${sel.id}`, { card_access: draft, ...(person.actions ? { actions: [...acts] } : {}) });
      setPerson((p) => ({ ...p, card_access: data.card_access, last_changed: data.last_changed, actions: data.actions ?? p.actions })); if (data.actions) setActs(new Set(data.actions)); toast.success(`Saved · ${data.changed} change(s)`);
    } catch (e) { setError(errMsg(e)); }
    setBusy(false);
  };
  const saveRole = async () => {
    setBusy(true); setError(null);
    try { await apiClient.post("/access/roles", { title: roleTitle, audience: sel.kind, card_access: draft, permissions: [...acts] }); toast.success(`Role "${roleTitle}" saved`); setRoleTitle(""); loadPeople(); } catch (e) { setError(errMsg(e)); }
    setBusy(false);
  };
  if (!cat || !people) return <div className="text-xs text-nex-muted" data-testid="am-loading">{error || "Loading access matrix…"}</div>;
  const roles = people.roles.filter((r) => r.audience === sel?.kind);
  const others = [...people.staff.filter((p) => !p.is_super_admin).map((p) => ["staff", p]), ...people.partners.map((p) => ["partner", p])].filter(([, p]) => p.id !== sel?.id);
  return (
    <div data-testid="access-matrix" className="space-y-4">
      <div className={`grid grid-cols-1 gap-5 ${fixed ? "" : "md:grid-cols-[220px_1fr]"}`}>
        {!fixed && <People people={people} sel={sel} pick={pick} />}
        <div className="space-y-3 min-w-0">
          <ErrorLine testId="am-error">{error}</ErrorLine>
          {!sel && <div className="text-sm text-nex-muted" data-testid="am-pick-hint">Pick a staff member, partner or contract vendor to open their access matrix.</div>}
          {sel && !person && !error && <div className="text-xs text-nex-muted">Loading…</div>}
          {person && <>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h3 data-testid="am-person-name" className="font-serif text-lg text-slate-100">{person.name}</h3>
              <span className="text-xs text-nex-muted">{sel.kind === "partner" ? `Partner · ${pretty(person.partner_type)}` : sel.kind === "vendor" ? "Contract vendor" : sel.kind === "leader" ? "Resident Leader" : person.is_super_admin ? "Super admin" : "Staff"}</span>
              <span data-testid="am-last-changed" className="text-[11px] text-nex-muted ml-auto">{person.last_changed ? `Last changed by ${person.last_changed.by?.name || "—"} · ${fmtDateTime(person.last_changed.at)}` : "Never changed"}</span>
            </div>
            {person.is_super_admin ? <div data-testid="am-super-admin" className="text-sm text-emerald-300 border border-emerald-400/20 bg-emerald-500/5 rounded-sm px-3 py-2">Super admin — always has full access to every card. This can't be changed, so nobody can be locked out.</div> : <>
              {sel.kind !== "staff" && <div className="text-xs text-nex-muted">Cards only decide what they can open and edit. They still only see their assigned residents.</div>}
              <div className="flex flex-wrap items-center gap-2">
                <select value={copy} onChange={(e) => doCopy(e.target.value)} data-testid="am-copy-from" className={selCls} aria-label="Copy from">
                  <option value="">Copy from…</option>
                  <optgroup label="People">{others.map(([k, p]) => <option key={p.id} value={`${k}:${p.id}`}>{p.name} ({k})</option>)}</optgroup>
                  {roles.length > 0 && <optgroup label="Roles">{roles.map((r) => <option key={r.id} value={`role:${r.id}`}>{r.title}</option>)}</optgroup>}
                </select>
                {sel.kind !== "vendor" && sel.kind !== "leader" && <><input value={roleTitle} onChange={(e) => setRoleTitle(e.target.value)} placeholder="Role name" data-testid="am-role-title" className={`${inputCls} !w-40 py-1.5`} />
                <button type="button" disabled={!roleTitle.trim() || busy} onClick={saveRole} data-testid="am-save-role" className={`${btn} border-white/20 text-nex-silver hover:bg-white/5`}>Save as role</button></>}
                <button type="button" disabled={!dirty || busy} onClick={() => { setDraft(person.card_access || {}); setActs(new Set(person.actions || [])); }} data-testid="am-reset" className={`${btn} border-white/20 text-nex-muted hover:bg-white/5 ml-auto`}>Undo</button>
                <button type="button" disabled={!dirty || busy} onClick={save} data-testid="am-save" className={`${btn} border-nex-gold/50 text-nex-gold hover:bg-nex-gold/10`}>{busy ? "Saving…" : "Save"}</button>
              </div>
            </>}
            <div className="space-y-2" data-testid="am-engines">{engines.map((e) => <EngineRow key={e.id} engine={e} access={person.is_super_admin ? Object.fromEntries(e.cards.map((c) => [c.id, "edit"])) : draft} set={set} setMany={setMany} locked={locked}
              actionsFor={person.is_super_admin ? null : actionsFor} on={acts} toggle={toggle} />)}</div>
            {!person.is_super_admin && loose.length > 0 && <div className="border border-white/10 rounded-sm p-3"><ActionList actions={loose} on={acts} toggle={toggle} locked={locked} testid="am-loose-actions" /></div>}
          </>}
        </div>
      </div>
      {!fixed && <MigrationReport />}
    </div>
  );
}
