import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { reApi, errMsg, rePref, reWorkflowClient, pretty } from "@/lib/residentApi";
import { useAuth } from "@/lib/auth";
import WorkflowContent from "@/components/nds/windows/finance/WorkflowContent";
import { btnGold, field } from "@/components/nds/windows/finance/parts";

const TYPES = ["altercation", "medical", "property_damage", "rule_violation", "security", "other"];

function IncidentForm({ onDone, onCancel }) {
  const [f, setF] = useState({ property_id: "", resident_ids: [], incident_date: new Date().toISOString().slice(0, 10), incident_type: "altercation", description: "", action_taken: "" });
  const [props, setProps] = useState([]);
  const [res, setRes] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    reApi.get("/properties").then((d) => setProps(d.properties)).catch(() => {});
    reApi.get("/residents", { status: "active" }).then((d) => setRes(d.residents)).catch(() => {});
  }, []);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const toggle = (id) => setF((s) => ({ ...s, resident_ids: s.resident_ids.includes(id) ? s.resident_ids.filter((x) => x !== id) : [...s.resident_ids, id] }));
  const submit = async (e) => {
    e.preventDefault(); setBusy(true);
    try { const d = await reApi.post("/sanctuary/incidents", f); toast.success(d.sms_sent ? "Incident filed — SMS sent" : "Incident filed — SMS not sent"); onDone(); }
    catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} data-testid="re-inc-form" className="p-4 border border-nex-gold/30 rounded-sm space-y-3 bg-white/[0.02]">
      <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
        <select required value={f.property_id} onChange={set("property_id")} data-testid="re-inc-form-property_id" className={field}><option value="">Property…</option>{props.map((p) => <option key={p.id} value={p.id}>{p.property_name || p.name}</option>)}</select>
        <select value={f.incident_type} onChange={set("incident_type")} data-testid="re-inc-form-incident_type" className={field}>{TYPES.map((t) => <option key={t} value={t}>{pretty(t)}</option>)}</select>
        <input type="date" required value={f.incident_date} onChange={set("incident_date")} data-testid="re-inc-form-incident_date" className={field} />
        <textarea required rows={2} placeholder="What happened" value={f.description} onChange={set("description")} data-testid="re-inc-form-description" className={`${field} md:col-span-2`} />
        <input placeholder="Action taken" value={f.action_taken} onChange={set("action_taken")} data-testid="re-inc-form-action_taken" className={field} />
      </div>
      <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">{res.map((r) => <button key={r.id} type="button" onClick={() => toggle(r.id)} aria-pressed={f.resident_ids.includes(r.id)} data-testid={`re-inc-form-res-${r.id}`} className={`px-2 py-0.5 rounded-full border text-[10px] ${f.resident_ids.includes(r.id) ? "border-nex-gold text-nex-gold" : "border-white/10 text-nex-muted"}`}>{r.first_name} {r.last_name}</button>)}</div>
      <div className="flex justify-end gap-2"><button type="button" onClick={onCancel} data-testid="re-inc-form-cancel" className="text-xs text-nex-muted">Cancel</button><button type="submit" disabled={busy} data-testid="re-inc-form-submit" className={btnGold}>File incident</button></div>
    </form>
  );
}

const useCanNcn = () => { const { user } = useAuth(); return user?.role === "super_admin" || (user?.staff_permissions || []).includes("case_manager"); };

/** Incident report: assign Non Compliance Notices — $10.00 restitution per resident per NCN, verified into the loan at the next session. */
function NcnPanel({ rec, reload }) {
  const can = useCanNcn();
  const [names, setNames] = useState({});
  const [sel, setSel] = useState([]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { reApi.get("/residents", { status: "all" }).then((d) => setNames(Object.fromEntries(d.residents.map((r) => [r.id, `${r.preferred_name || r.first_name} ${r.last_name}`])))).catch(() => {}); }, []);
  const ncns = rec.ncns || [];
  if (!rec.resident_ids.length || (!can && !ncns.length)) return null;
  const toggle = (id) => setSel((x) => (x.includes(id) ? x.filter((y) => y !== id) : [...x, id]));
  const submit = async () => {
    setBusy(true);
    try { await reApi.post(`/sanctuary/incidents/${rec.id}/ncn`, { resident_ids: sel, reason }); toast.success(`${sel.length} NCN(s) assigned · $${(sel.length * 10).toFixed(2)} restitution`); setSel([]); setReason(""); reload(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <section className="p-3 border border-red-400/30 rounded-sm space-y-2" data-testid="re-inc-ncn">
      <div className="text-sm text-red-100 font-medium">Non Compliance Notice (NCN) · $10.00 restitution each</div>
      <p className="text-[11px] text-nex-muted">Each NCN waits in "Penalties to verify" and is added to the resident's line of credit at their next session.</p>
      {can && <><div className="flex flex-wrap gap-2">{rec.resident_ids.map((id) => {
        const n = ncns.filter((x) => x.resident_id === id).length;
        return (
          <button key={id} type="button" onClick={() => toggle(id)} aria-pressed={sel.includes(id)} data-testid={`re-inc-ncn-res-${id}`}
            className={`px-2.5 py-1 border rounded-sm text-xs ${sel.includes(id) ? "border-red-300 text-red-100 bg-red-400/10" : "border-white/15 text-nex-silver"}`}>
            {names[id] || "Resident"}{n ? ` · ${n} NCN` : ""}</button>);
      })}</div>
      <div className="flex flex-wrap gap-2">
        <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for the NCN (required)" data-testid="re-inc-ncn-reason" className={`${field} flex-1 min-w-[200px]`} />
        <button type="button" disabled={busy || !sel.length || !reason.trim()} onClick={submit} data-testid="re-inc-ncn-submit" className={btnGold}>
          Assign {sel.length || ""} NCN{sel.length === 1 ? "" : "s"}{sel.length ? ` · $${(sel.length * 10).toFixed(2)}` : ""}</button>
      </div></>}
      {ncns.length > 0 && <ul className="pt-2 border-t border-white/10 space-y-1" data-testid="re-inc-ncn-list">{ncns.map((x) => (
        <li key={x.id} className="text-[11px] text-nex-muted" data-testid={`re-inc-ncn-${x.id}`}>{x.at.slice(0, 10)} · {names[x.resident_id] || "Resident"} · ${x.amount.toFixed(2)} · {x.reason} · {x.by?.name}</li>))}</ul>}
    </section>
  );
}

export const INCIDENT_CFG = {
  After: NcnPanel,
  key: "incidents", api: "/sanctuary/incidents", client: reWorkflowClient, pref: rePref, testid: "re-inc", label: "Incident", plural: "incidents", noLedger: true, noDocs: true, CreateForm: IncidentForm,
  summaryTone: "red", summaryText: (s) => `${s.open} open · ${s.escalated} escalated`,
  chips: { open: ["red", "Open"], resolved: ["blue", "Resolved"], escalated: ["orange", "Escalated"], closed: ["grey", "Closed"] },
  form: [],
  actions: [
    { name: "resolve", label: "Resolve", bulk: true, from: ["open", "escalated"], sa: true, tone: "blue", note: true, placeholder: "Resolution notes (required)" },
    { name: "escalate", label: "Escalate", from: ["open", "resolved"], sa: true, tone: "red", note: true, placeholder: "Why escalate (required)" },
    { name: "close", label: "Close", bulk: true, from: ["open", "resolved", "escalated"], sa: true, tone: "green", note: true, optionalNote: true, placeholder: "Closing notes (optional)" },
  ],
  row: (r) => <><span className="text-nex-silver font-medium">{pretty(r.incident_type)}</span><span className="text-xs text-nex-muted">{r.property_name} · {r.incident_date}</span><span className="text-xs text-nex-muted truncate max-w-[220px]">{r.description}</span></>,
  amount: (r) => <span data-testid={`re-inc-sms-${r.id}`} className={`font-mono text-[10px] uppercase ${r.sms_sent ? "text-emerald-300" : "text-yellow-300"}`}>{r.sms_sent ? "SMS sent" : "SMS not sent"}</span>,
  title: (r) => `${pretty(r.incident_type)} · ${r.property_name}`,
  fields: (r) => [["Date", r.incident_date], ["Property", r.property_name], ["Residents involved", r.resident_ids.length], ["NCNs", (r.ncns || []).length ? `${r.ncns.length} · $${(r.ncns.length * 10).toFixed(2)} restitution` : "None"], ["Description", r.description], ["Action taken", r.action_taken],
    ["Reported by", r.reported_by?.name], ["SMS", r.sms_sent ? `Sent (${r.sms_attempts.length} recipients)` : `Not sent${r.sms_attempts.length ? ` — ${r.sms_attempts.map((a) => a.status).join(", ")}` : " — no recipients"}`],
    ["Resolution notes", r.resolution_notes], ["Resolved", r.resolved_at && `${r.resolved_by?.name} · ${r.resolved_at.slice(0, 10)}`]],
};
export default function ReIncidentsContent() { return <WorkflowContent cfg={INCIDENT_CFG} />; }
