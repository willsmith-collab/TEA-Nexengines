import React, { useEffect, useState } from "react";
import { Plus, Link2, Copy, Ban, Loader2, AlertTriangle, CheckCircle2 } from "lucide-react";
import { toast } from "sonner";
import { reApi, errMsg, fmtDateTime, pretty } from "@/lib/residentApi";
import { inputCls, labelCls, GoldButton, GhostButton, Pill, Empty, ErrorLine } from "./ui";
import { PillarProgress, STATUS_TONE } from "./PillarProgress";

function MagicLink({ residentId }) {
  const [status, setStatus] = useState(null);
  const [link, setLink] = useState("");
  const load = () => reApi.get(`/residents/${residentId}/portal-token`).then(setStatus).catch(() => {});
  useEffect(() => { load(); }, [residentId]); // eslint-disable-line react-hooks/exhaustive-deps
  const issue = async () => {
    const d = await reApi.post(`/residents/${residentId}/portal-token`);
    setLink(`${window.location.origin}${d.path}`); load();
  };
  const revoke = async () => { await reApi.del(`/residents/${residentId}/portal-token`); setLink(""); load(); };
  const copy = async () => { try { await navigator.clipboard.writeText(link); toast.success("Link copied"); } catch { toast.error("Copy failed"); } };
  return (
    <div data-testid="pillar-magic-link" className="p-3 border border-white/10 rounded-sm space-y-2">
      <div className="flex items-center gap-2">
        <Link2 className="h-3.5 w-3.5 text-nex-gold" />
        <span className={labelCls + " !mb-0"}>Resident portal link</span>
        <Pill tone={status?.active ? "green" : "dim"} data-testid="pillar-magic-link-status">{status?.active ? "active" : "none"}</Pill>
        <div className="ml-auto flex gap-2">
          <GoldButton data-testid="pillar-magic-link-generate" onClick={issue}>{status?.active ? "Issue new link" : "Generate link"}</GoldButton>
          {status?.active && <GhostButton data-testid="pillar-magic-link-revoke" onClick={revoke}><Ban className="h-3 w-3" /> Revoke</GhostButton>}
        </div>
      </div>
      {link && (
        <div className="flex gap-2">
          <input data-testid="pillar-magic-link-url" readOnly value={link} className={inputCls + " font-mono text-xs"} />
          <GhostButton data-testid="pillar-magic-link-copy" onClick={copy}><Copy className="h-3 w-3" /> Copy</GhostButton>
        </div>
      )}
      <p className="text-[11px] text-nex-muted">Links work until revoked. Issuing a new link revokes the old one. The full link is shown only once.</p>
    </div>
  );
}

function NewAssignment({ residentId, pillars, onCreated, defaultPillar = "" }) {
  const [pillarId, setPillarId] = useState(defaultPillar);
  const [week, setWeek] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const create = async () => {
    setBusy(true); setError(null);
    try {
      await reApi.post(`/residents/${residentId}/pillar-assignments`, { pillar_id: pillarId, ...(week ? { program_week: Number(week) } : {}) });
      setWeek(""); onCreated();
    } catch (e) { setError(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="p-3 border border-white/10 rounded-sm space-y-2">
      <div className="grid sm:grid-cols-[1fr_120px_auto] gap-2">
        <select data-testid="pillar-new-pillar" value={pillarId} onChange={(e) => setPillarId(e.target.value)} className={inputCls}>
          <option value="">Choose pillar…</option>
          {pillars.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <input data-testid="pillar-new-week" type="number" min={1} value={week} placeholder="Next week" onChange={(e) => setWeek(e.target.value)} className={inputCls} />
        <GoldButton data-testid="pillar-new-create" onClick={create} disabled={!pillarId || busy}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3" />} New assignment
        </GoldButton>
      </div>
      <ErrorLine testId="pillar-new-error">{error}</ErrorLine>
    </div>
  );
}

function StaffResponse({ assignment, onDone }) {
  const [text, setText] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true); setError(null);
    try {
      const r = await reApi.post(`/pillar-assignments/${assignment.id}/staff-response`, { response: text });
      toast.success(r.phase_advanced ? `Verified · advanced to Phase ${r.phase_advanced.to_phase}` : "Verified · payout posted");
      onDone();
    } catch (e) { setError(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="mt-2 space-y-2">
      <textarea data-testid={`pillar-staff-response-${assignment.id}`} rows={3} value={text} onChange={(e) => setText(e.target.value)}
        placeholder="Staff assessment (min 250 characters)…" className={inputCls} />
      <div className="flex items-center gap-2">
        <span className={`font-mono text-[10px] ${text.trim().length >= 250 ? "text-emerald-300" : "text-nex-muted"}`}>{text.trim().length}/250</span>
        <GoldButton data-testid={`pillar-staff-verify-${assignment.id}`} onClick={send} disabled={busy || text.trim().length < 250} className="ml-auto">
          <CheckCircle2 className="h-3 w-3" /> Verify
        </GoldButton>
      </div>
      <ErrorLine testId={`pillar-staff-error-${assignment.id}`}>{error}</ErrorLine>
    </div>
  );
}

function AssignmentCard({ a, pillar, hw, onChanged }) {
  return (
    <li data-testid={`pillar-assignment-${a.id}`} className="p-3 border border-white/5 bg-white/[0.02] rounded-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="h-2 w-2 rounded-full" style={{ background: pillar?.color_hex }} />
        <span className="text-sm text-nex-silver">{pillar?.name}</span>
        <Pill tone="dim">Week {a.program_week}</Pill>
        <Pill tone={STATUS_TONE[a.status]} data-testid={`pillar-assignment-status-${a.id}`}>{pretty(a.status)}</Pill>
        {hw?.urgent && <Pill tone="red"><AlertTriangle className="h-3 w-3 mr-1" />urgent</Pill>}
        <span className="ml-auto text-[11px] text-nex-muted">{fmtDateTime(a.assigned_at)}</span>
      </div>
      <p className="mt-2 text-sm text-nex-silver/90">{a.node_snapshot?.question_text}</p>
      {a.selected_option && (
        <div className="mt-2 text-xs text-nex-muted">
          <span className="text-nex-gold">{a.selected_option.letter}.</span> {a.selected_option.text}
          <p className="mt-1 italic text-nex-silver/70">“{a.resident_reason}”</p>
        </div>
      )}
      {hw && <div className="mt-2 text-[11px] text-nex-muted">Homework: {hw.title} · <span className="uppercase">{pretty(hw.status)}</span></div>}
      {a.status === "resident_submitted" && <StaffResponse assignment={a} onDone={onChanged} />}
      {a.staff_response && <p className="mt-2 text-xs text-emerald-200/80">Staff: {a.staff_response}</p>}
    </li>
  );
}

export default function PillarResidentPanel({ win }) {
  const { residentId, pillarId } = win.payload || {};
  const resident = { id: residentId };
  const [pillars, setPillars] = useState([]);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [scope, setScope] = useState(pillarId || "all");
  const load = () => reApi.get(`/residents/${residentId}/pillar-summary`).then(setData).catch((e) => setError(errMsg(e)));
  useEffect(() => {
    reApi.get("/pillars").then((d) => setPillars(d.pillars)).catch(() => {});
    load();
  }, [residentId]); // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = () => { load(); window.dispatchEvent(new Event("pillar-board:refresh")); };
  if (error) return <p className="text-red-300 text-sm">{error}</p>;
  if (!data) return <div className="flex items-center gap-2 text-nex-muted"><Loader2 className="h-4 w-4 animate-spin" /> Loading pillars…</div>;
  const byId = Object.fromEntries(pillars.map((p) => [p.id, p]));
  const hwById = Object.fromEntries(data.homework.map((h) => [h.id, h]));
  const inScope = (x) => scope === "all" || x.pillar_id === scope;
  const assignments = data.assignments.filter(inScope);
  const current = data.homework.filter(inScope).find((h) => !["verified", "waived"].includes(h.status));
  const st = data.participant_state;
  return (
    <div data-testid="pillar-resident-panel" className="space-y-4 p-5">
      <div className="flex flex-wrap gap-2 font-mono text-[10px] tracking-[0.18em] uppercase text-nex-muted">
        <span data-testid="pillar-state-day">Day {st.program_day_current}</span>·
        <span data-testid="pillar-state-week">Expected week {st.expected_week}</span>·
        <span data-testid="pillar-state-pct">{st.completion_pct}% complete</span>·
        <span data-testid="pillar-state-pace" className={st.pace_status === "BEHIND" ? "text-red-300" : "text-emerald-300"}>{pretty(st.pace_status)}</span>
      </div>
      <PillarProgress pillars={pillars} state={st} />
      <div data-testid="pillar-current-homework" className="p-3 border border-nex-gold/30 rounded-sm bg-nex-gold/5">
        <div className={labelCls}>Current homework</div>
        {current ? (
          <div>
            <div className="text-sm text-nex-silver">{current.title} <Pill tone={STATUS_TONE[current.status]}>{pretty(current.status)}</Pill></div>
            {current.steps?.length > 0 && <ol className="mt-1 list-decimal ml-5 text-xs text-nex-silver/80 space-y-0.5">{current.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}
          </div>
        ) : <p className="text-sm text-nex-muted">No open homework.</p>}
      </div>
      <NewAssignment residentId={resident.id} pillars={pillars} onCreated={refresh} defaultPillar={pillarId || ""} />
      <MagicLink residentId={resident.id} />
      <div>
        <div className="flex items-center gap-2 mb-2">
          <div className={labelCls + " !mb-0"}>Assignment history · {assignments.length}</div>
          <select data-testid="pillar-panel-scope" value={scope} onChange={(e) => setScope(e.target.value)} className={inputCls + " !w-auto ml-auto !py-1 text-xs"}>
            <option value="all">All pillars</option>
            {pillars.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>
        {!assignments.length ? <Empty testId="pillar-assignments-empty">No pillar assignments yet.</Empty> : (
          <ul className="space-y-2">
            {assignments.map((a) => <AssignmentCard key={a.id} a={a} pillar={byId[a.pillar_id]} hw={hwById[a.homework_task_id]} onChanged={refresh} />)}
          </ul>
        )}
      </div>
    </div>
  );
}
